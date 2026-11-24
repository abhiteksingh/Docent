from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from backend.app.config.settings import settings
from backend.app.database.base_model import Base
import logging

logger = logging.getLogger(__name__)

db_url = settings.async_database_url
is_postgres = "postgresql" in db_url

engine_kwargs = {
    "future": True,
    "echo": False,
    "pool_pre_ping": True,
}

if is_postgres:
    engine_kwargs["connect_args"] = {"ssl": "require"}
    engine_kwargs["pool_size"] = 5
    engine_kwargs["max_overflow"] = 2

# Create the async engine
engine = create_async_engine(db_url, **engine_kwargs)

# Session factory for generating async sessions
async_session = async_sessionmaker(
    engine,
    expire_on_commit=False,
    class_=AsyncSession
)
AsyncSessionLocal = async_session

async def init_db() -> None:
    """Creates the database schema if tables do not exist."""
    # Import models here to register them with metadata
    from backend.app.models.chat_model import Chat
    from backend.app.models.message_model import Message
    
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            from sqlalchemy import text
            if is_postgres:
                await conn.execute(text("ALTER TABLE chats ADD COLUMN IF NOT EXISTS user_id VARCHAR(64);"))
                await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chats_user_id ON chats (user_id);"))
                # Enable RLS on public tables to satisfy Supabase security policies
                await conn.execute(text("ALTER TABLE chats ENABLE ROW LEVEL SECURITY;"))
                await conn.execute(text("ALTER TABLE messages ENABLE ROW LEVEL SECURITY;"))
        logger.info(f"Database schema initialized successfully via {'PostgreSQL (Supabase)' if is_postgres else 'SQLite'}.")
    except Exception as e:
        logger.critical(f"Failed to initialize database: {e}")
        raise e

async def get_db():
    """Dependency provider yielding async database sessions."""
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()
