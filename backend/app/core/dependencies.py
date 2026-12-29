from typing import Dict, Any, Optional, Callable
from fastapi import Request, HTTPException, Depends, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.session import get_db
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.core.auth import get_current_user
from backend.app.services.vector_service import PineconeVectorService
from backend.app.workspaces.types import WorkspaceType

def get_chat_repo(db: AsyncSession = Depends(get_db)) -> SQLAlchemyChatRepository:
    return SQLAlchemyChatRepository(db)

async def resolve_workspace_vector_service(
    request: Request,
    workspace_type: Optional[str],
    factory: Callable[[], PineconeVectorService],
) -> Optional[PineconeVectorService]:
    if workspace_type and workspace_type.strip().lower() == WorkspaceType.INTERVIEW_SIMULATOR.value:
        return None
    provider = request.app.dependency_overrides.get(factory, factory)
    return await run_in_threadpool(provider)

async def _resolve_authorized_chat(
    request: Request,
    chat_repo: SQLAlchemyChatRepository,
    current_user: Dict[str, Any],
    include_heavy: bool
) -> Dict[str, Any]:
    chat_id = request.path_params.get("chat_id")
    if not chat_id and "application/json" in request.headers.get("content-type", ""):
        try:
            body = await request.json()
            if isinstance(body, dict):
                chat_id = body.get("chat_id")
        except Exception:
            chat_id = None

    if not chat_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'chat_id' in request."
        )

    user_id = current_user.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User identifier missing from authenticated token."
        )

    chat = await chat_repo.get_chat(chat_id, user_id=user_id, include_heavy=include_heavy)
    if not chat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This chat isn't available."
        )

    return chat

async def get_authorized_chat(
    request: Request,
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: Dict[str, Any] = Depends(get_current_user)
) -> Dict[str, Any]:
    return await _resolve_authorized_chat(request, chat_repo, current_user, include_heavy=True)

async def get_authorized_chat_metadata(
    request: Request,
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: Dict[str, Any] = Depends(get_current_user)
) -> Dict[str, Any]:
    return await _resolve_authorized_chat(request, chat_repo, current_user, include_heavy=False)
