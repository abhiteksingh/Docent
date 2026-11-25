from datetime import datetime, timezone
from sqlalchemy import String, DateTime, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import List, Optional
from backend.app.database.base_model import Base

class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="processing", nullable=False)
    workspace_type: Mapped[str] = mapped_column(String, default="general-workspace", nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    raw_text: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True, deferred_raiseload=True)
    chunks_json: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True, deferred_raiseload=True)
    analysis_results_json: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    table_data_json: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True, deferred_raiseload=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    messages: Mapped[List["Message"]] = relationship(
        "Message", back_populates="chat", cascade="all, delete-orphan", passive_deletes=True
    )
