import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from time import monotonic
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.config.settings import settings
from backend.app.database.session import init_db, async_session
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.controllers import upload_controller, chat_controller
from backend.app.controllers.contact_controller import router as contact_router
from backend.app.services.parser_service import UploadRefused

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s in %(module)s: %(message)s"
)
logger = logging.getLogger(__name__)
READINESS_TIMEOUT_SECONDS = 2
VECTOR_READINESS_TTL_SECONDS = 30
UPLOAD_RECOVERY_INTERVAL_SECONDS = 30
UPLOAD_FORM_OVERHEAD_BYTES = 1024 * 1024
UPLOAD_BODY_LIMIT_DETAIL = "That upload is too large. Try fewer files."


class UploadBodyTooLarge(UploadRefused, OSError):
    def __init__(self):
        super().__init__(status_code=413, detail=UPLOAD_BODY_LIMIT_DETAIL)


class UploadBodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        if scope["type"] != "http" or scope["method"] != "POST" or path != "/upload":
            await self.app(scope, receive, send)
            return

        limit = settings.max_upload_batch_bytes + UPLOAD_FORM_OVERHEAD_BYTES
        try:
            content_length = int(Headers(scope=scope).get("content-length", "0"))
        except ValueError:
            content_length = 0
        if content_length > limit:
            response = JSONResponse(status_code=413, content={"detail": UPLOAD_BODY_LIMIT_DETAIL, "public": True})
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise UploadBodyTooLarge()
            return message

        await self.app(scope, limited_receive, send)


class ContactBodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope.get("path", "").removeprefix(scope.get("root_path", "")) != "/contact":
            await self.app(scope, receive, send)
            return
        chunks = []
        size = 0
        while True:
            event = await receive()
            if event["type"] != "http.request":
                return
            chunk = event.get("body", b"")
            size += len(chunk)
            if size > 32768:
                await JSONResponse(status_code=413, content={"detail": "Message is too large."})(scope, receive, send)
                return
            chunks.append(chunk)
            if not event.get("more_body", False):
                break
        body = b"".join(chunks)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

async def recover_uploads(app: FastAPI) -> None:
    try:
        async with async_session() as session:
            repo = SQLAlchemyChatRepository(session)
            reconciled = await repo.reconcile_stuck_processing_chats(vector_service=app.state.vector_service)
            if reconciled:
                logger.warning("Marked %s interrupted upload(s) as failed", len(reconciled))
    except Exception as rec_err:
        logger.error("Upload recovery failed (%s)", type(rec_err).__name__)


async def recover_uploads_periodically(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(UPLOAD_RECOVERY_INTERVAL_SECONDS)
        await recover_uploads(app)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    app.state.vector_service = None
    app.state.vector_readiness = (0.0, False)
    app.state.vector_readiness_lock = asyncio.Lock()
    try:
        override = app.dependency_overrides.get(upload_controller.get_vector_service)
        app.state.vector_service = (override or upload_controller.get_vector_service)()
    except Exception as v_err:
        logger.warning("Vector service initialization failed (%s)", type(v_err).__name__)
    await recover_uploads(app)
    recovery_task = asyncio.create_task(recover_uploads_periodically(app))
    try:
        yield
    finally:
        recovery_task.cancel()
        with suppress(asyncio.CancelledError):
            await recovery_task

app = FastAPI(lifespan=lifespan)
app.add_middleware(UploadBodyLimitMiddleware)
app.add_middleware(ContactBodyLimitMiddleware)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _error: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Something in that request wasn't right. Check it and try again."})

@app.exception_handler(UploadRefused)
async def upload_refused(_request: Request, error: UploadRefused):
    return JSONResponse(status_code=error.status_code, content={"detail": error.detail, "public": True})

@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.include_router(upload_controller.router, tags=["upload"])
app.include_router(chat_controller.router, tags=["chat"])
app.include_router(contact_router, tags=["contact"])

@app.get("/health", tags=["system"])
async def health_check():
    return {"status": "ok", "app": "docent"}

@app.get("/ready", tags=["system"])
async def readiness_check(request: Request):
    try:
        async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
            async with async_session() as session:
                await session.execute(text("SELECT 1"))
    except Exception as e:
        logger.warning("Database readiness check failed (%s)", type(e).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database": "disconnected"},
        )

    if not await _vector_is_ready(request.app):
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database": "connected", "vector": "unavailable"},
        )
    return {"status": "ready", "database": "connected", "vector": "connected"}


async def _vector_is_ready(app: FastAPI) -> bool:
    service = getattr(app.state, "vector_service", None)
    if service is None:
        return False

    async with app.state.vector_readiness_lock:
        expires_at, ready = app.state.vector_readiness
        if monotonic() < expires_at:
            return ready

        try:
            async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
                await service.check_readiness(READINESS_TIMEOUT_SECONDS)
        except Exception as e:
            logger.warning("Vector readiness check failed (%s)", type(e).__name__)
            ready = False
        else:
            ready = True

        app.state.vector_readiness = (monotonic() + VECTOR_READINESS_TTL_SECONDS, ready)
        return ready
