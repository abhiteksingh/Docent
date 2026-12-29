from typing import List, Dict, Any
from backend.app.services.ai_usage import AIQuotaExceeded

MAX_HISTORY_CHARS = 12_000
_TRUNCATED_HISTORY = "[Earlier text omitted] "


def _limit_history(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    remaining = MAX_HISTORY_CHARS
    kept = []
    for message in reversed(messages):
        content = message["content"]
        overhead = len(message["role"]) + 4
        available = remaining - overhead
        if available <= 0:
            break
        if len(content) > available:
            if available > len(_TRUNCATED_HISTORY):
                kept.append({**message, "content": _TRUNCATED_HISTORY + content[-(available - len(_TRUNCATED_HISTORY)):]})
            break
        kept.append(message)
        remaining -= overhead + len(content)
    return list(reversed(kept))


def sanitize_error_message(err: Any) -> str:
    if isinstance(err, AIQuotaExceeded):
        return str(err)
    lower = str(err).strip().lower()
    if "sqlite3" in lower or "sqlalchemy" in lower or ("database" in lower and "locked" in lower):
        return "Docent is busy. Try again in a moment."
    if getattr(err, "status_code", None) == 413:
        return "That was too much for the AI to read at once. Try a shorter question or a smaller file."
    if getattr(err, "status_code", None) == 429 or "rate limit" in lower:
        return "Docent is busy. Try again in a minute."
    if "connection error" in lower or "connect error" in lower or "failed to connect" in lower or "timeout" in lower or "timed out" in lower or getattr(err, "status_code", None) in (500, 502, 503, 504):
        return "Docent can't reach the AI right now. Try again in a moment."
    if "no matching rows" in lower:
        return "No rows matched your query."
    if "couldn't answer that" in lower:
        return "Docent couldn't answer that. Try asking in another way."
    return "Something went wrong while generating the response. Please try again."


def build_cleaned_history(history: List[Dict[str, Any]], max_items: int = 10) -> str:
    cleaned = [
        {"role": message.get("role", "user"), "content": message["content"].strip()}
        for message in history
        if message.get("status") != "error" and (message.get("content") or "").strip()
    ]
    recent = _limit_history(cleaned[-max_items:] if max_items else cleaned)
    return "\n".join(f"{message['role']} : {message['content']}" for message in recent)
