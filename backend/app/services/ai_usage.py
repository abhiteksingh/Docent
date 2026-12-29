import asyncio
import hashlib
import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from time import monotonic
from uuid import uuid4

from anyio import CancelScope
from sqlalchemy import case, func, select, text, update
import tiktoken

from backend.app.database.session import async_session
from backend.app.config.settings import settings
from backend.app.models.ai_usage_model import AIQuotaCall, AIUsage, AITokenReservation

logger = logging.getLogger(__name__)
_action: ContextVar[tuple[dict[str, str], list[dict], list] | None] = ContextVar("ai_usage_action", default=None)


class AIQuotaExceeded(Exception):
    def __init__(self, shared: bool, reset_at: datetime):
        self.shared = shared
        self.reset_at = reset_at
        message = ("The AI service has reached its daily capacity." if shared
                   else "You've reached your daily AI limit.")
        super().__init__(f"{message} Try again after 00:00 UTC.")


async def _quota_lock(session):
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": 3372001057384157})
    elif dialect == "sqlite":
        await session.execute(text("BEGIN IMMEDIATE"))
    else:
        raise RuntimeError("Unsupported database for AI quota enforcement")


async def _reserve_quota(session, reservation: dict, model: str):
    caps = {
        "openai/gpt-oss-120b": settings.ai_daily_user_calls_120b,
        "openai/gpt-oss-20b": settings.ai_daily_user_calls_20b,
    }
    if model not in caps:
        raise RuntimeError("AI model is not configured for quota enforcement")
    await _quota_lock(session)
    now = reservation["created_at"]
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    reset_at = day_start + timedelta(days=1)
    is_user = AITokenReservation.user_id == reservation["user_id"]
    is_model = AIQuotaCall.model == model
    result = (await session.execute(
        select(
            func.coalesce(func.sum(case((is_user, func.coalesce(AITokenReservation.settled_tokens, AITokenReservation.reserved_tokens)), else_=0)), 0),
            func.coalesce(func.sum(case((is_user & is_model, 1), else_=0)), 0),
            func.coalesce(func.sum(case((is_model, 1), else_=0)), 0),
            func.coalesce(func.sum(case((is_model, func.coalesce(AITokenReservation.settled_tokens, AITokenReservation.reserved_tokens)), else_=0)), 0),
        ).select_from(AITokenReservation).join(AIQuotaCall, AIQuotaCall.reservation_id == AITokenReservation.id)
        .where(AITokenReservation.created_at >= day_start, AITokenReservation.created_at < reset_at)
    )).one()
    user_tokens, user_calls, shared_calls, shared_tokens = result
    if (shared_calls >= settings.ai_daily_shared_calls_per_model
            or shared_tokens + reservation["reserved_tokens"] > settings.ai_daily_shared_tokens_per_model):
        raise AIQuotaExceeded(shared=True, reset_at=reset_at)
    if user_calls >= caps[model] or user_tokens + reservation["reserved_tokens"] > settings.ai_daily_user_tokens:
        raise AIQuotaExceeded(shared=False, reset_at=reset_at)
    await session.execute(AITokenReservation.__table__.insert().values(**reservation))
    await session.execute(AIQuotaCall.__table__.insert().values(reservation_id=reservation["id"], model=model))


@lru_cache(maxsize=1)
def _tokenizer():
    try:
        url = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
        cache_dir = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR", os.path.join(tempfile.gettempdir(), "data-gym-cache")))
        cache_path = os.path.join(cache_dir, hashlib.sha1(url.encode()).hexdigest()) if cache_dir else ""
        if not cache_path or not os.path.isfile(cache_path):
            logger.warning("Tokenizer vocabulary is not cached; using byte estimate")
            return None
        with open(cache_path, "rb") as vocabulary:
            digest = hashlib.sha256(vocabulary.read()).hexdigest()
        if digest != "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d":
            logger.warning("Tokenizer vocabulary cache is invalid; using byte estimate")
            return None
        return tiktoken.get_encoding("o200k_harmony")
    except Exception as exc:
        logger.warning("Token estimator unavailable; using byte estimate (%s)", type(exc).__name__)
        return None


def _estimate_reservation(kwargs: dict, output_limit: int) -> int:
    payload = json.dumps({"messages": kwargs.get("messages"), "tools": kwargs.get("tools")}, ensure_ascii=False)
    tokenizer = _tokenizer() if kwargs.get("model") in {"openai/gpt-oss-120b", "openai/gpt-oss-20b"} else None
    if tokenizer is None:
        input_estimate = len(payload.encode("utf-8"))
    else:
        input_estimate = (len(tokenizer.encode_ordinary(payload)) * 6 + 4) // 5 + 64
    return input_estimate + min(output_limit, 2048)


@asynccontextmanager
async def track_ai_action(user_id: str, workspace_type: str, action: str):
    records = []
    active_streams = []
    context = dict(user_id=user_id, workspace_type=workspace_type, action=action, action_id=str(uuid4()))
    token = _action.set((context, records, active_streams) if user_id else None)
    try:
        yield context
    finally:
        _action.reset(token)
        if records:
            with CancelScope(shield=True):
                for stream in active_streams:
                    close = getattr(stream, "close", None)
                    if close:
                        try:
                            async with asyncio.timeout(3):
                                await close()
                        except Exception as exc:
                            logger.warning("AI stream cleanup failed (%s)", type(exc).__name__)
                try:
                    async with asyncio.timeout(3), async_session() as session:
                        if settings.ai_quota_enabled:
                            await _quota_lock(session)
                        await session.execute(AIUsage.__table__.insert().inline(), [
                            {key: value for key, value in record.items() if key != "reservation_id"}
                            for record in records
                        ])
                        for record in records:
                            if record.get("reservation_id"):
                                input_tokens = record["input_tokens"]
                                output_tokens = record["output_tokens"]
                                total = input_tokens + output_tokens if input_tokens is not None and output_tokens is not None else None
                                await session.execute(
                                    update(AITokenReservation).where(AITokenReservation.id == record["reservation_id"])
                                    .values(settled_tokens=total, status="settled" if total is not None else "estimated")
                                )
                        await session.commit()
                except Exception as exc:
                    logger.warning("AI usage recording failed (%s)", type(exc).__name__)


def _capture_usage(record: dict, response) -> None:
    usage = getattr(response, "usage", None)
    if usage is None:
        usage = getattr(getattr(response, "x_groq", None), "usage", None)
    if usage is not None:
        details = getattr(usage, "prompt_tokens_details", None)
        for column, value in (
            ("input_tokens", getattr(usage, "prompt_tokens", None)),
            ("output_tokens", getattr(usage, "completion_tokens", None)),
            ("cached_input_tokens", getattr(details, "cached_tokens", None)),
        ):
            if type(value) is int and value >= 0:
                record[column] = value


async def _settle_completed_call(record: dict) -> None:
    if not settings.ai_quota_enabled or record["input_tokens"] is None or record["output_tokens"] is None:
        return
    try:
        with CancelScope(shield=True):
            async with asyncio.timeout(3), async_session() as session:
                await _quota_lock(session)
                await session.execute(
                    update(AITokenReservation).where(AITokenReservation.id == record["reservation_id"])
                    .values(settled_tokens=record["input_tokens"] + record["output_tokens"], status="settled")
                )
                await session.commit()
    except Exception as exc:
        logger.warning("AI reservation settlement delayed (%s)", type(exc).__name__)


async def create_completion(client, stage: str, **kwargs):
    action = _action.get()
    if action is None:
        if settings.ai_quota_enabled:
            raise RuntimeError("AI quota requires an authenticated action")
        return await client.chat.completions.create(**kwargs)
    context, records, active_streams = action
    output_limit = kwargs.get("max_tokens") or kwargs.get("max_completion_tokens") or 8192
    if not kwargs.get("max_tokens") and not kwargs.get("max_completion_tokens"):
        kwargs["max_completion_tokens"] = output_limit
    reservation_id = str(uuid4())
    reservation = dict(
        id=reservation_id, action_id=context["action_id"], user_id=context["user_id"],
        workspace_type=context["workspace_type"], stage=stage,
        reserved_tokens=_estimate_reservation(kwargs, output_limit), status="reserved",
        created_at=datetime.now(timezone.utc),
    )
    async with async_session() as session:
        if settings.ai_quota_enabled:
            try:
                await _reserve_quota(session, reservation, kwargs["model"])
            except AIQuotaExceeded as exc:
                context["quota_error"] = str(exc)
                raise
        else:
            await session.execute(AITokenReservation.__table__.insert().values(**reservation))
        await session.commit()
    record = dict(**context, stage=stage, model=kwargs["model"], status="interrupted",
                  created_at=datetime.now(timezone.utc), input_tokens=None, output_tokens=None,
                  cached_input_tokens=None, duration_ms=None, reservation_id=reservation_id)
    records.append(record)
    started = monotonic()
    try:
        response = await client.chat.completions.create(**kwargs)
    except Exception as exc:
        record["status"] = "rate_limited" if getattr(exc, "status_code", None) == 429 else "failed"
        record["duration_ms"] = round((monotonic() - started) * 1000)
        raise
    if kwargs.get("stream"):
        active_streams.append(response)
        return _track_stream(response, record, started, active_streams)
    _capture_usage(record, response)
    record["status"] = "completed"
    record["duration_ms"] = round((monotonic() - started) * 1000)
    await _settle_completed_call(record)
    return response


async def _track_stream(stream, record: dict, started: float, active_streams: list):
    try:
        async for chunk in stream:
            _capture_usage(record, chunk)
            yield chunk
        record["status"] = "completed"
        active_streams.remove(stream)
    except Exception as exc:
        record["status"] = "rate_limited" if getattr(exc, "status_code", None) == 429 else "failed"
        raise
    finally:
        record["duration_ms"] = round((monotonic() - started) * 1000)
        await _settle_completed_call(record)
