from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List
from dotenv import load_dotenv
import os

from pathlib import Path

# Dynamically locate and load the .env file relative to file directory
_CONFIG_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _CONFIG_DIR.parent.parent
_ROOT_DIR = _BACKEND_DIR.parent

if (_BACKEND_DIR / ".env").exists():
    load_dotenv(_BACKEND_DIR / ".env")
elif (_ROOT_DIR / ".env").exists():
    load_dotenv(_ROOT_DIR / ".env")
else:
    load_dotenv()


class Settings(BaseSettings):
    groq_api_key: str
    pinecone_api_key: str
    pinecone_index_name: str = "pdf-chatbot"
    database_url: str = "sqlite+aiosqlite:///:memory:"
    llm_model: str = "openai/gpt-oss-120b"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    parent_chunk_size: int = 1200
    parent_chunk_overlap: int = 200
    child_chunk_size: int = 300
    child_chunk_overlap: int = 50
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    supabase_url: str = ""
    supabase_jwt_secret: str = ""

    # Storage and memory caps (protect 500 MB Supabase free tier)
    max_upload_mb: int = 20
    max_docs_per_user: int = 20
    max_stored_bytes_per_chat: int = 5 * 1024 * 1024  # 5 MB per chat
    chat_ttl_days: int = 30

    model_config = SettingsConfigDict(
        extra="ignore"
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    @property
    def async_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://") and not url.startswith("postgresql+asyncpg://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        # Strip sslmode from query parameters as asyncpg expects connect_args={"ssl": ...}
        if "?" in url:
            base, query = url.split("?", 1)
            params = [p for p in query.split("&") if not p.lower().startswith("sslmode=")]
            url = base + (("?" + "&".join(params)) if params else "")
        return url

settings = Settings()
