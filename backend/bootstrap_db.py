import asyncio

from sqlalchemy import text

from backend.app.database.base_model import Base
from backend.app.database.session import engine, is_postgres
from backend.app.models.ai_usage_model import AIUsage, AITokenReservation, AIQuotaCall
from backend.app.models.chat_model import Chat
from backend.app.models.message_model import Message


async def main() -> None:
    if not is_postgres:
        raise SystemExit("Set DATABASE_URL to the PostgreSQL owner's connection before setup.")

    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL search_path TO public"))
            await conn.run_sync(Base.metadata.create_all, tables=[Chat.__table__, Message.__table__, AIUsage.__table__, AITokenReservation.__table__, AIQuotaCall.__table__])
            await conn.execute(text("ALTER TABLE public.ai_quota_calls ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text("ALTER TABLE public.ai_token_reservations ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text("ALTER TABLE public.ai_usage ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text("ALTER TABLE public.chats ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text("ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY"))
    finally:
        await engine.dispose()

    print("PostgreSQL tables are ready.")


if __name__ == "__main__":
    asyncio.run(main())
