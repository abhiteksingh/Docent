import gzip
import json
from typing import Any, Optional, Union

GZIP_MAGIC = b"\x1f\x8b"

def compress_json(obj: Any) -> Optional[bytes]:
    """
    Serializes an object to compact JSON (no whitespace) and compresses with gzip level 6.
    Returns None if obj is None.
    """
    if obj is None:
        return None
    compact_str = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return gzip.compress(compact_str.encode("utf-8"), compresslevel=6)

def decompress_json(data: Optional[Union[bytes, str, memoryview]]) -> Any:
    """
    Decompresses gzip bytes and returns the parsed JSON object.
    Idempotent: safely handles already-decompressed strings, legacy uncompressed bytes,
    and memoryview buffers from DB drivers.
    """
    if data is None or data == b"" or data == "":
        return None
    if isinstance(data, memoryview):
        data = bytes(data)
    if isinstance(data, bytes):
        if data.startswith(GZIP_MAGIC):
            decompressed = gzip.decompress(data).decode("utf-8")
            return json.loads(decompressed)
        # Uncompressed bytes fallback
        return json.loads(data.decode("utf-8"))
    if isinstance(data, str):
        # Legacy string fallback
        return json.loads(data)
    return data

def compress_text(text: Optional[str]) -> Optional[bytes]:
    """
    Compresses a string using UTF-8 encoding and gzip level 6.
    Returns None if text is None.
    """
    if text is None:
        return None
    return gzip.compress(text.encode("utf-8"), compresslevel=6)

def decompress_text(data: Optional[Union[bytes, str, memoryview]]) -> Optional[str]:
    """
    Decompresses gzip bytes and returns a UTF-8 string.
    Idempotent: safely handles uncompressed strings, legacy byte buffers, and memoryviews.
    """
    if data is None:
        return None
    if isinstance(data, memoryview):
        data = bytes(data)
    if isinstance(data, bytes):
        if data.startswith(GZIP_MAGIC):
            return gzip.decompress(data).decode("utf-8")
        return data.decode("utf-8", errors="replace")
    if isinstance(data, str):
        return data
    return str(data)
