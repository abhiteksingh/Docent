import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.app.config.settings import settings
from backend.app.database.session import init_db, async_session
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.controllers import upload_controller, chat_controller

# Configure structured logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s in %(module)s: %(message)s"
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing system components and database tables under clean app structure...")
    await init_db()
    try:
        vec_service = None
        try:
            from backend.app.controllers.upload_controller import get_vector_service
            override = app.dependency_overrides.get(get_vector_service)
            if override:
                vec_service = override()
            else:
                vec_service = get_vector_service()
        except Exception as v_err:
            logger.warning(f"Vector service initialization skipped during startup reconciliation: {v_err}")

        async with async_session() as session:
            repo = SQLAlchemyChatRepository(session)
            reconciled = await repo.reconcile_stuck_processing_chats(max_age_minutes=15, vector_service=vec_service)
            if reconciled:
                logger.warning(f"Startup reconciliation: marked {len(reconciled)} orphaned/stuck chat(s) as 'failed' and purged vectors: {reconciled}")
    except Exception as rec_err:
        logger.error(f"Error during startup chat reconciliation: {rec_err}")
    yield
    logger.info("Shutting down backend services...")

app = FastAPI(lifespan=lifespan)

@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

# Setup CORS using origins from configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

# Register controllers/routers
app.include_router(upload_controller.router, tags=["upload"])
app.include_router(chat_controller.router, tags=["chat"])

@app.get("/health", tags=["system"])
async def health_check():
    """Liveness probe: verifies the FastAPI application and event loop are responsive."""
    return {"status": "ok", "app": "docent"}

@app.get("/ready", tags=["system"])
async def readiness_check():
    """Readiness probe: verifies database connectivity before accepting live traffic."""
    try:
        async with async_session() as session:
            await session.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception as e:
        logger.error(f"Readiness check failed: {e}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "database": "disconnected", "error": str(e)}
        )
