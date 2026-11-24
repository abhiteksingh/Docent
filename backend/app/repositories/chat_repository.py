from datetime import datetime, timezone, timedelta
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Dict, Any, Optional
import uuid
import json

from backend.app.models.chat_model import Chat
from backend.app.models.message_model import Message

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

    async def get_chat(self, chat_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        stmt = select(Chat).where(Chat.id == chat_id)
        if user_id is not None:
            stmt = stmt.where(Chat.user_id == user_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if not chat:
            return None
        return {
            "chat_id": chat.id,
            "title": chat.title,
            "status": chat.status,
            "user_id": chat.user_id,
            "raw_text": chat.raw_text,
            "chunks_json": chat.chunks_json,
            "workspace_type": chat.workspace_type,
            "analysis_results_json": chat.analysis_results_json,
            "table_data_json": chat.table_data_json,
            "created_at": chat.created_at.isoformat() if getattr(chat, "created_at", None) else None,
            "updated_at": chat.updated_at.isoformat() if getattr(chat, "updated_at", None) else None
        }

    async def reconcile_stuck_processing_chats(self, max_age_minutes: int = 15, vector_service: Optional[Any] = None) -> List[str]:
        """
        Reconciles any chats stuck in 'processing' state older than max_age_minutes
        (e.g., due to ungraceful worker termination, container restart, OOM),
        purges their Pinecone vector namespaces, and marks them as 'failed'.
        Returns list of reconciled chat_ids.
        """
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
                    # Never let vector cleanup error abort startup reconciliation
                    pass

        if reconciled_ids:
            await self.session.commit()
        return reconciled_ids

    async def load_chats(self, user_id: str, workspace_type: Optional[str] = None) -> List[Dict[str, Any]]:
        if not user_id:
            raise ValueError("user_id is strictly required to load chats.")
        stmt = select(Chat).where(Chat.user_id == user_id)
        if workspace_type:
            stmt = stmt.where(Chat.workspace_type == workspace_type)
        result = await self.session.execute(stmt)
        chats = result.scalars().all()
        return [{"chat_id": chat.id, "title": chat.title, "status": chat.status, "workspace_type": chat.workspace_type, "user_id": chat.user_id, "analysis_results_json": chat.analysis_results_json} for chat in chats]

    async def delete_chat(self, chat_id: str, user_id: str) -> None:
        if not user_id:
            raise ValueError("user_id is strictly required to delete a chat.")
        stmt = select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            await self.session.delete(chat)
            await self.session.commit()
 
    async def update_chat_status(self, chat_id: str, status: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.status = status
            await self.session.commit()
 
    async def update_chat_raw_text(self, chat_id: str, raw_text: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.raw_text = raw_text
            await self.session.commit()

    async def update_chat_chunks(self, chat_id: str, chunks_json: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.chunks_json = chunks_json
            await self.session.commit()

    async def update_chat_analysis_results(self, chat_id: str, analysis_results_json: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.analysis_results_json = analysis_results_json
            await self.session.commit()

    async def update_chat_table_data(self, chat_id: str, table_data_json: str) -> None:
        stmt = select(Chat).where(Chat.id == chat_id)
        result = await self.session.execute(stmt)
        chat = result.scalar_one_or_none()
        if chat:
            chat.table_data_json = table_data_json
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
