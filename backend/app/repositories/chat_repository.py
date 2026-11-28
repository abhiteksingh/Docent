from datetime import datetime, timezone, timedelta
from sqlalchemy import update, delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import load_only, defer, undefer
from typing import List, Dict, Any, Optional, Union
import uuid
import json

from backend.app.models.chat_model import Chat
from backend.app.models.message_model import Message
from backend.app.services.compression_service import (
    compress_json,
    decompress_json,
    compress_text,
    decompress_text
)

class SQLAlchemyChatRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_chat(self, title: str, user_id: str, workspace_type: str = "general-workspace") -> str:
        if not user_id:
            raise ValueError("user_id is strictly required to create a chat.")
        chat_id = str(uuid.uuid4())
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

            # Reconstruct raw_text on the fly if not stored in DB (STEP 3 duplication removal)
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

    async def reconcile_stuck_processing_chats(self, max_age_minutes: int = 15, vector_service: Optional[Any] = None) -> List[str]:
        threshold = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
        stmt = select(Chat).where(Chat.status == "processing", Chat.created_at <= threshold)
        result = await self.session.execute(stmt)
        stuck_chats = result.scalars().all()

        reconciled_ids: List[str] = []
        for chat in stuck_chats:
            chat.status = "failed"
            chat.updated_at = datetime.now(timezone.utc)
            reconciled_ids.append(chat.id)
            if vector_service:
                try:
                    await vector_service.delete_index(chat.id)
                except Exception:
                    pass

        if reconciled_ids:
            await self.session.commit()
        return reconciled_ids

    async def load_chats(self, user_id: str, workspace_type: Optional[str] = None) -> List[Dict[str, Any]]:
        if not user_id:
            raise ValueError("user_id is strictly required to load chats.")
        stmt = (
            select(Chat)
            .options(
                load_only(
                    Chat.id, Chat.title, Chat.status, Chat.workspace_type,
                    Chat.user_id, Chat.analysis_results_json, Chat.created_at, Chat.updated_at
                )
            )
            .where(Chat.user_id == user_id)
        )
        if workspace_type:
            stmt = stmt.where(Chat.workspace_type == workspace_type)
        result = await self.session.execute(stmt)
        chats = result.scalars().all()
        return [{"chat_id": chat.id, "title": chat.title, "status": chat.status, "workspace_type": chat.workspace_type, "user_id": chat.user_id, "analysis_results_json": chat.analysis_results_json} for chat in chats]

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

    async def cleanup_expired_chats(self, ttl_days: int = 30, vector_service: Optional[Any] = None) -> int:
        threshold = datetime.now(timezone.utc) - timedelta(days=ttl_days)
        stmt = select(Chat.id).where(Chat.created_at <= threshold)
        result = await self.session.execute(stmt)
        expired_ids = result.scalars().all()
        for cid in expired_ids:
            if vector_service:
                try:
                    await vector_service.delete_index(cid)
                except Exception:
                    pass
        if expired_ids:
            del_stmt = delete(Chat).where(Chat.id.in_(expired_ids))
            await self.session.execute(del_stmt)
            await self.session.commit()
            from backend.app.database.locks import release_chat_lock
            for cid in expired_ids:
                await release_chat_lock(cid)
        return len(expired_ids)
 
    async def update_chat_status(self, chat_id: str, status: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.status = status
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()
 
    async def update_chat_raw_text(self, chat_id: str, raw_text: Optional[str]) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.raw_text = compress_text(raw_text) if raw_text else None
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

    async def update_chat_chunks(self, chat_id: str, chunks_data: Optional[Union[str, List[dict]]]) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            if isinstance(chunks_data, str):
                chunks_obj = json.loads(chunks_data)
            else:
                chunks_obj = chunks_data
            chat.chunks_json = compress_json(chunks_obj) if chunks_obj else None
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

    async def update_chat_analysis_results(self, chat_id: str, analysis_results_json: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.analysis_results_json = analysis_results_json
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

    async def update_chat_table_data(self, chat_id: str, table_data: Optional[Union[str, List[dict]]]) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            if isinstance(table_data, str):
                table_obj = json.loads(table_data)
            else:
                table_obj = table_data
            chat.table_data_json = compress_json(table_obj) if table_obj else None
            chat.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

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
