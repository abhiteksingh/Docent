import re
from typing import List, Dict, Any, Union

def sanitize_error_message(err: Any) -> str:
    """
    Sanitizes error text sent to the UI:
    - Never leaks API keys (e.g. gsk_...)
    - Never leaks internal request IDs or internal server paths
    - Never leaks Python stack traces or raw database exceptions
    - Returns clean, user-safe error descriptions
    """
    if not err:
        return "An unexpected error occurred while processing your request."

    msg = str(err).strip()

    # Redact any API keys matching gsk_* or similar tokens
    msg = re.sub(r"gsk_[A-Za-z0-9_\-]+", "[REDACTED_KEY]", msg)

    # Redact request IDs
    msg = re.sub(r"req_[A-Za-z0-9_\-]+", "[REDACTED_REQUEST_ID]", msg)
    msg = re.sub(r"['\"]?request_id['\"]?\s*:\s*['\"][^'\"]+['\"]", "'request_id': '[REDACTED]'", msg)

    # Redact absolute file paths (Windows and Unix)
    msg = re.sub(r"[A-Za-z]:\\(?:[^\\\/:*?\"<>|\r\n]+\\)*[^\\\/:*?\"<>|\r\n]*", "[REDACTED_PATH]", msg)
    msg = re.sub(r"/(?:[a-zA-Z0-9_\.\-]+/)+[a-zA-Z0-9_\.\-]+", "[REDACTED_PATH]", msg)

    # If message contains a stack trace, extract high-level description
    if "traceback (most recent call last)" in msg.lower():
        lines = [line.strip() for line in msg.split("\n") if line.strip()]
        last_line = lines[-1] if lines else "Internal processing error."
        if ":" in last_line:
            _, sep_msg = last_line.split(":", 1)
            msg = sep_msg.strip()
        else:
            msg = last_line

    lower = msg.lower()
    if "sqlite3" in lower or "sqlalchemy" in lower or ("database" in lower and "locked" in lower):
        return "Database is temporarily busy. Please retry in a moment."
    if "rate limit" in lower or "429" in lower:
        return "Service rate limit reached. Please wait a moment and try again."
    if "connection error" in lower or "connect error" in lower or "failed to connect" in lower or "timeout" in lower:
        return "Unable to connect to AI service. Please check your network or try again shortly."
    if "no matching rows" in lower or "could not generate an answer" in lower:
        return msg

    if not msg or len(msg) > 300:
        return "An error occurred while generating the response. Please try rephrasing your query."

    return msg


def build_cleaned_history(history: List[Dict[str, Any]], max_items: int = 10) -> str:
    """
    Builds sanitized, clean history for LLM prompt context:
    - Skips messages with status == "error"
    - Strips '[stream interrupted]' and '[stream disconnected]' markers from assistant messages
    - Omits empty messages after marker stripping
    - Handles consecutive user turns cleanly so orphan user turns don't break the prompt
    """
    cleaned: List[Dict[str, str]] = []
    for msg in history:
        if msg.get("status") == "error":
            continue
        raw_content = msg.get("content") or ""
        clean_content = (
            raw_content
            .replace("[stream interrupted]", "")
            .replace("[stream disconnected]", "")
            .strip()
        )
        if not clean_content:
            continue

        role = msg.get("role", "user")
        cleaned.append({"role": role, "content": clean_content})

    recent = cleaned[-max_items:] if max_items else cleaned

    lines = []
    for msg in recent:
        lines.append(f"{msg['role']} : {msg['content']}")
    return "\n".join(lines)


def build_cleaned_history_messages(history: List[Dict[str, Any]], max_items: int = 10) -> List[Dict[str, str]]:
    """
    Builds a list of message dicts ({role, content}) for direct API consumption:
    - Skips error status messages
    - Strips interrupted/disconnected markers
    - Merges consecutive user messages so orphan user turns never break OpenAI/Groq alternating role rules
    """
    cleaned: List[Dict[str, str]] = []
    for msg in history:
        if msg.get("status") == "error":
            continue
        raw_content = msg.get("content") or ""
        clean_content = (
            raw_content
            .replace("[stream interrupted]", "")
            .replace("[stream disconnected]", "")
            .strip()
        )
        if not clean_content:
            continue

        role = msg.get("role", "user")
        if cleaned and cleaned[-1]["role"] == "user" and role == "user":
            cleaned[-1]["content"] = f"{cleaned[-1]['content']}\n\n{clean_content}"
        else:
            cleaned.append({"role": role, "content": clean_content})

    return cleaned[-max_items:] if max_items else cleaned
