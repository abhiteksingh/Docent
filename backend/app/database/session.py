from contextlib import asynccontextmanager
from hashlib import blake2b

from sqlalchemy import event, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from backend.app.config.settings import settings
from backend.app.database.base_model import Base

db_url = make_url(settings.async_database_url)
is_postgres = db_url.get_backend_name() == "postgresql"
POSTGRES_POOL_SIZE = 5

engine_kwargs = {
    "future": True,
    "echo": False,
    "hide_parameters": True,
    "pool_pre_ping": True,
}

if is_postgres:
    ssl_mode = db_url.query.get("sslmode")
    if ssl_mode not in ("verify-ca", "verify-full"):
        ssl_mode = "require"
    db_url = db_url.difference_update_query(["sslmode"])
    engine_kwargs["connect_args"] = {"ssl": ssl_mode}
    engine_kwargs["pool_size"] = POSTGRES_POOL_SIZE
    engine_kwargs["max_overflow"] = 2

engine = create_async_engine(db_url, **engine_kwargs)

if db_url.get_backend_name() == "sqlite":
    @event.listens_for(engine.sync_engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

async_session = async_sessionmaker(
    engine,
    expire_on_commit=False,
    class_=AsyncSession
)

_local_uploads: set[str] = set()
_postgres_uploads: set[str] = set()
MAX_POSTGRES_UPLOADS = POSTGRES_POOL_SIZE


class UploadOwnershipLost(RuntimeError):
    pass


class UploadClaim:
    def __init__(self, session=None, key=None, pid=None):
        self.session = session
        self.key = key
        self.pid = pid

    async def check(self):
        if self.session is None:
            return
        try:
            held = await self.session.scalar(text("""
                SELECT pg_backend_pid() = :pid AND EXISTS (
                    SELECT 1 FROM pg_locks
                    WHERE locktype = 'advisory' AND granted AND pid = pg_backend_pid()
                      AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
                      AND classid = :high AND objid = :low AND objsubid = 1
                )
            """), {"pid": self.pid, "high": (self.key >> 32) & 0xffffffff, "low": self.key & 0xffffffff})
            await self.session.commit()
        except SQLAlchemyError as exc:
            raise UploadOwnershipLost from exc
        if not held:
            raise UploadOwnershipLost


@asynccontextmanager
async def claim_upload(chat_id, bind, *, new_upload=False):
    if bind.dialect.name != "postgresql":
        if chat_id in _local_uploads:
            yield None
            return
        _local_uploads.add(chat_id)
        try:
            yield UploadClaim()
        finally:
            _local_uploads.remove(chat_id)
        return

    if new_upload and len(_postgres_uploads) >= MAX_POSTGRES_UPLOADS:
        yield None
        return
    if new_upload:
        _postgres_uploads.add(chat_id)
    try:
        key = int.from_bytes(blake2b(chat_id.encode(), digest_size=8, person=b"docent upload").digest(), "big", signed=True)
        async with bind.connect() as conn:
            try:
                pid = await conn.scalar(text("SELECT pg_backend_pid() WHERE pg_try_advisory_lock(:key)"), {"key": key})
                await conn.commit()
                if pid is None:
                    yield None
                    return
                async with async_session(bind=conn) as session:
                    yield UploadClaim(session, key, pid)
                if not conn.invalidated:
                    unlocked = await conn.scalar(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                    await conn.commit()
                    if not unlocked:
                        await conn.invalidate()
            except BaseException:
                await conn.invalidate()
                raise
    finally:
        if new_upload:
            _postgres_uploads.remove(chat_id)

async def init_db() -> None:
    from backend.app.models.ai_usage_model import AIUsage, AITokenReservation, AIQuotaCall
    from backend.app.models.chat_model import Chat
    from backend.app.models.message_model import Message

    if is_postgres:
        async with engine.connect() as conn:
            tables = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
        required = {Chat.__tablename__, Message.__tablename__, AIUsage.__tablename__, AITokenReservation.__tablename__}
        if settings.ai_quota_enabled:
            required.add(AIQuotaCall.__tablename__)
        missing = required.difference(tables)
        if missing:
            raise RuntimeError(
                f"PostgreSQL tables missing: {', '.join(sorted(missing))}. "
                "Run python -m backend.bootstrap_db as the database owner."
            )
        return

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

async def get_db():
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()
