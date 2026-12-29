from collections import deque
from copy import copy
import logging
from os.path import basename
from traceback import walk_tb


class SafeExceptionFormatter(logging.Formatter):
    def format(self, record):
        record = copy(record)
        record.exc_text = None
        record.stack_info = None
        return super().format(record)

    def formatException(self, exc_info):
        _, exception, _ = exc_info
        pending = [exception]
        seen = set()
        lines = []
        while pending and len(seen) < 8:
            error = pending.pop()
            if error is None or id(error) in seen:
                continue
            seen.add(id(error))
            lines.append(type(error).__name__)
            for frame, line in deque(walk_tb(error.__traceback__), maxlen=12):
                code = frame.f_code
                lines.append(f"  {basename(code.co_filename)}:{line} in {code.co_name}")
            if isinstance(error, BaseExceptionGroup):
                pending.extend(reversed(error.exceptions[:8]))
            cause = error.__cause__
            if cause is None and not error.__suppress_context__:
                cause = error.__context__
            pending.append(cause)
        return "\n".join(lines)


def protect_lifespan(app):
    async def protected(scope, receive, send):
        if scope["type"] != "lifespan":
            return await app(scope, receive, send)

        async def safe_send(message):
            if message["type"] in {"lifespan.startup.failed", "lifespan.shutdown.failed"}:
                message = {"type": message["type"]}
            await send(message)

        try:
            await app(scope, receive, safe_send)
        except Exception:
            logging.getLogger(__name__).exception("Docent lifecycle failed")
            raise

    return protected
