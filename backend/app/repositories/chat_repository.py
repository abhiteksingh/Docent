from datetime import datetime, timezone
from sqlalchemy import and_, or_, update, delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import defer, undefer
from typing import List, Dict, Any, Optional
import uuid
import json
import logging

from backend.app.database.session import claim_upload
from backend.app.models.chat_model import Chat
from backend.app.models.message_model import Message
from backend.app.services.compression_service import (
    compress_json,
    decompress_json,
    compress_text,
    decompress_text
)

logger = logging.getLogger(__name__)
UPLOAD_INTERRUPTED = "This upload was interrupted. Please upload the file again."

class SQLAlchemyChatRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_chat(self, title: str, user_id: str, workspace_type: str = "general-workspace", *, chat_id: Optional[str] = None) -> str:
        if not user_id:
            raise ValueError("user_id is strictly required to create a chat.")
        chat_id = chat_id or str(uuid.uuid4())
        new_chat = Chat(id=chat_id, title=title, status="processing", workspace_type=workspace_type, user_id=user_id)
        self.session.add(new_chat)
        await self.session.commit()
        return chat_id

    async def get_chat(self, chat_id: str, user_id: Optional[str] = None, include_heavy: bool = True) -> Optional[Dict[str, Any]]:
        stmt = select(Chat).where(Chat.id == chat_id)
        if user_id is not None:
            stmt = stmt.where(Chat.user_id == user_id)
        if include_heavy:
            stmt = stmt.options(undefer(Chat.raw_text), undefer(Chat.chunks_json), undefer(Chat.table_data_json))
        else:
            stmt = stmt.options(defer(Chat.raw_text), defer(Chat.chunks_json), defer(Chat.table_data_json))

        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if not chat:
            return None

        raw_text_val = None
        chunks_json_val = None
        table_data_json_val = None
        if include_heavy:
            raw_text_val = decompress_text(chat.raw_text)
            decomp_chunks = decompress_json(chat.chunks_json)
            chunks_json_val = json.dumps(decomp_chunks, separators=(",", ":")) if decomp_chunks is not None else None
            decomp_table = decompress_json(chat.table_data_json)
            table_data_json_val = json.dumps(decomp_table, separators=(",", ":")) if decomp_table is not None else None

            if raw_text_val is None and decomp_chunks and isinstance(decomp_chunks, list):
                raw_text_val = "\n".join([
                    c.get("parent") or c.get("child") or c.get("text") or ""
                    for c in decomp_chunks
                    if isinstance(c, dict)
                ])

        return {
            "chat_id": chat.id,
            "title": chat.title,
            "status": chat.status,
            "user_id": chat.user_id,
            "raw_text": raw_text_val,
            "chunks_json": chunks_json_val,
            "workspace_type": chat.workspace_type,
            "analysis_results_json": chat.analysis_results_json,
            "table_data_json": table_data_json_val,
            "created_at": chat.created_at.isoformat() if getattr(chat, "created_at", None) else None,
            "updated_at": chat.updated_at.isoformat() if getattr(chat, "updated_at", None) else None
        }

    async def reconcile_stuck_processing_chats(self, vector_service: Optional[Any] = None) -> List[str]:
        result = await self.session.scalars(select(Chat.id).where(Chat.status == "processing"))
        candidates = result.all()
        await self.session.rollback()
        reconciled_ids: List[str] = []
        for chat_id in candidates:
            async with claim_upload(chat_id, self.session.bind) as claim:
                if claim is None:
                    continue
                repo = SQLAlchemyChatRepository(claim.session or self.session)
                chat = await repo.get_chat(chat_id, include_heavy=False)
                await repo.session.rollback()
                if not chat or chat["status"] != "processing":
                    continue
                if vector_service is not None and chat["workspace_type"] != "interview-simulator":
                    await claim.check()
                    try:
                        await vector_service.delete_index(chat_id)
                    except Exception as exc:
                        logger.warning("Interrupted upload vector cleanup failed for %s (%s)", chat_id, type(exc).__name__)
                await claim.check()
                await repo.fail_upload(chat_id, UPLOAD_INTERRUPTED)
                reconciled_ids.append(chat_id)
        return reconciled_ids

    async def fail_upload(self, chat_id: str, message: str) -> None:
        await self.session.execute(
            update(Chat).where(Chat.id == chat_id, Chat.status == "processing").values(
                status="failed", raw_text=None, chunks_json=None, table_data_json=None,
                analysis_results_json=json.dumps({"upload_error": message}),
            )
        )
        await self.session.commit()

    async def load_chats(self, user_id: str, workspace_type: Optional[str] = None, limit: int = 50, before_created_at: Optional[datetime] = None, before_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if not user_id:
            raise ValueError("user_id is strictly required to load chats.")
        stmt = (
            select(Chat.id, Chat.title, Chat.status, Chat.workspace_type, Chat.created_at)
            .where(Chat.user_id == user_id)
        )
        if workspace_type:
            stmt = stmt.where(Chat.workspace_type == workspace_type)
        if before_created_at is not None and before_id is not None:
            stmt = stmt.where(or_(Chat.created_at < before_created_at, and_(Chat.created_at == before_created_at, Chat.id < before_id)))
        stmt = stmt.order_by(Chat.created_at.desc(), Chat.id.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return [{"chat_id": chat.id, "title": chat.title, "status": chat.status, "workspace_type": chat.workspace_type, "created_at": chat.created_at.isoformat()} for chat in result]

    async def load_chat_statuses(self, user_id: str, workspace_type: str, chat_ids: List[str]) -> List[Dict[str, Any]]:
        stmt = select(Chat.id, Chat.status).where(
            Chat.user_id == user_id, Chat.workspace_type == workspace_type, Chat.id.in_(chat_ids)
        )
        result = await self.session.execute(stmt)
        return [{"chat_id": row.id, "status": row.status} for row in result]

    async def delete_chat(self, chat_id: str, user_id: str) -> None:
        if not user_id:
            raise ValueError("user_id is strictly required to delete a chat.")
        stmt = delete(Chat).where(Chat.id == chat_id, Chat.user_id == user_id)
        await self.session.execute(stmt)
        await self.session.commit()

    async def count_user_chats(self, user_id: str) -> int:
        stmt = select(func.count(Chat.id)).where(Chat.user_id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def update_chat_status(self, chat_id: str, status: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.status = status
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

    async def save_upload_document(
        self, chat_id: str, raw_text: Optional[str], chunks: list, rows: Optional[list], max_bytes: int
    ) -> bool:
        chat = await self.session.get(Chat, chat_id)
        if chat is None:
            return False

        raw_blob = compress_text(raw_text) if raw_text else None
        chunks_blob = compress_json(chunks) if chunks else None
        rows_blob = compress_json(rows) if rows else None
        stored_bytes = sum(len(blob) for blob in (raw_blob, chunks_blob, rows_blob) if blob is not None)
        if stored_bytes > max_bytes:
            chat.status = "failed"
            chat.analysis_results_json = json.dumps({
                "upload_error": "This file holds more than Docent can save. Try a smaller one."
            })
        else:
            chat.raw_text = raw_blob
            chat.chunks_json = chunks_blob
            chat.table_data_json = rows_blob
        chat.updated_at = datetime.now(timezone.utc)
        await self.session.commit()
        return stored_bytes <= max_bytes

    async def update_chat_analysis_results(self, chat_id: str, analysis_results_json: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.analysis_results_json = analysis_results_json
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

    async def save_analysis_if_current(
        self, chat_id: str, user_id: str, expected_json: Optional[str], updated_json: str
    ) -> bool:
        await self.session.rollback()
        saved_id = await self.session.scalar(
            update(Chat).where(
                Chat.id == chat_id,
                Chat.user_id == user_id,
                Chat.analysis_results_json.is_not_distinct_from(expected_json),
            ).values(analysis_results_json=updated_json).returning(Chat.id)
        )
        await self.session.commit()
        return saved_id is not None

    async def save_message(
        self,
        chat_id: str,
        role: str,
        content: str,
        token_count: Optional[int],
        citations_json: Optional[str] = None,
        status: str = "complete"
    ) -> None:
        new_message = Message(
            chat_id=chat_id,
            role=role,
            content=content,
            token_count=token_count,
            citations_json=citations_json,
            status=status
        )
        self.session.add(new_message)
        await self.session.commit()

    async def load_messages(self, chat_id: str) -> List[Dict[str, Any]]:
        stmt = select(Message).where(Message.chat_id == chat_id).order_by(Message.id)
        result = await self.session.execute(stmt)
        messages = result.scalars().all()
        return [
            {
                "role": msg.role,
                "content": msg.content,
                "token_count": msg.token_count,
                "citations": json.loads(msg.citations_json) if msg.citations_json else [],
                "status": getattr(msg, "status", None) or "complete"
            }
            for msg in messages
        ]

    async def load_recent_messages(self, chat_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        stmt = select(Message).where(Message.chat_id == chat_id).order_by(Message.id.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return [
            {"role": msg.role, "content": msg.content, "status": msg.status or "complete"}
            for msg in reversed(result.scalars().all())
        ]
