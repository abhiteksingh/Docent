import gzip
import json
from typing import Any, Optional

def compress_json(obj: Any) -> Optional[bytes]:
    if obj is None:
        return None
    compact_str = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return gzip.compress(compact_str.encode("utf-8"), compresslevel=6)

def decompress_json(data: Optional[bytes]) -> Any:
    return json.loads(gzip.decompress(data)) if data else None

def compress_text(text: Optional[str]) -> Optional[bytes]:
    if text is None:
        return None
    return gzip.compress(text.encode("utf-8"), compresslevel=6)

def decompress_text(data: Optional[bytes]) -> Optional[str]:
    return gzip.decompress(data).decode("utf-8") if data else None
