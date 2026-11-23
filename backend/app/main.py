import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
        async with async_session() as session:
            repo = SQLAlchemyChatRepository(session)
            reconciled = await repo.reconcile_stuck_processing_chats(max_age_minutes=15)
            if reconciled > 0:
                logger.warning(f"Startup reconciliation: marked {reconciled} orphaned/stuck chat(s) as 'failed'.")
    except Exception as rec_err:
        logger.error(f"Error during startup chat reconciliation: {rec_err}")
    yield
    logger.info("Shutting down backend services...")

app = FastAPI(lifespan=lifespan)

# Setup CORS using origins from configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register controllers/routers
app.include_router(upload_controller.router, tags=["upload"])
app.include_router(chat_controller.router, tags=["chat"])
