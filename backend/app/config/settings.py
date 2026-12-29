from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List
from dotenv import load_dotenv

from pathlib import Path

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
    ai_quota_enabled: bool = False
    ai_daily_user_tokens: int = 10000
    ai_daily_user_calls_120b: int = 6
    ai_daily_user_calls_20b: int = 4
    ai_daily_shared_calls_per_model: int = 80
    ai_daily_shared_tokens_per_model: int = 160000
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    cors_allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    supabase_url: str = ""
    supabase_jwt_secret: str = ""
    resend_api_key: str = ""
    contact_email: str = ""
    contact_sender: str = "Docent <onboarding@resend.dev>"

    max_upload_mb: int = 20
    max_upload_batch_bytes: int = 20 * 1024 * 1024
    max_upload_files: int = 3
    max_docs_per_user: int = 20
    max_stored_bytes_per_chat: int = 5 * 1024 * 1024

    model_config = SettingsConfigDict(
        extra="ignore",
        hide_input_in_errors=True,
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
        return url

settings = Settings()
