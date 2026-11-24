import os
import json
import logging
from typing import Optional, Any
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config.settings import settings
from backend.app.database.session import get_db, async_session
import inspect
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.services.vector_service import PineconeVectorService
from backend.app.services.parser_service import (
    extract_file_text,
    extract_spreadsheet_payload,
    split_parent_child_by_page,
    validate_zip_archive,
)
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.registry import get_workspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.core.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter()

# Instantiate services lazily
_vector_service = None


def get_vector_service() -> PineconeVectorService:
    global _vector_service
    if _vector_service is None:
        _vector_service = PineconeVectorService()
    return _vector_service

def get_chat_repo(db: AsyncSession = Depends(get_db)) -> SQLAlchemyChatRepository:
    return SQLAlchemyChatRepository(db)

async def bg_process_pdf(
    chat_id: str,
    file_payloads: list[tuple[str, bytes]],
    vector_service: PineconeVectorService,
    chat_repo: Optional[SQLAlchemyChatRepository] = None,
    session_factory: Any = None
):
    logger.info(f"Background PDF processing started for chat {chat_id}...")
    
    async def _execute_with_repo(repo: SQLAlchemyChatRepository):
        chat = await repo.get_chat(chat_id, include_heavy=False)
        raw_ws = chat.get("workspace_type") if chat else WorkspaceType.GENERAL_WORKSPACE.value
        try:
            wt = WorkspaceType.from_str(raw_ws)
        except ValueError:
            logger.warning(f"Unknown workspace_type '{raw_ws}' in chat {chat_id}, defaulting to general-workspace")
            wt = WorkspaceType.GENERAL_WORKSPACE
        w_config = get_workspace_config(wt)

        structured_rows = None
        total_rows_meta = None
        if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
            pages_data, structured_rows, total_file_rows = await extract_spreadsheet_payload(file_payloads)
            total_rows_meta = {
                "total_rows": total_file_rows,
                "ingested_rows": len(structured_rows),
                "is_capped": total_file_rows > 50_000
            }
        else:
            pages_data = await extract_file_text(file_payloads)

        if not pages_data:
            logger.warning(f"Background processing: No extractable text in files for chat {chat_id}.")
            await repo.update_chat_status(chat_id, "failed")
            return

        full_text = "\n".join([page["text"] for page in pages_data])
        # Step 3: Remove duplication - raw_text stored for INTERVIEW_SIMULATOR (full prompt injection) and CONTRACT_AUDITOR (exact clause quotes without overlap artifacts)
        raw_text_to_store = full_text if wt in (WorkspaceType.INTERVIEW_SIMULATOR, WorkspaceType.CONTRACT_AUDITOR) else None
        await repo.update_chat_raw_text(chat_id, raw_text_to_store)

        # table_data_json stored only for SPREADSHEET_ANALYTICS; None for all other workspaces
        table_data_to_store = json.dumps(structured_rows, separators=(",", ":")) if (wt == WorkspaceType.SPREADSHEET_ANALYTICS and structured_rows is not None) else None
        await repo.update_chat_table_data(chat_id, table_data_to_store)

        chunks = split_parent_child_by_page(pages_data, w_config.ingestion)
        # Compact chunk JSON without pretty-printing or superfluous formatting
        chunks_json_to_store = json.dumps(chunks, separators=(",", ":"))
        await repo.update_chat_chunks(chat_id, chunks_json_to_store)
        await vector_service.create_index(chat_id, chunks)
        
        # Delegate to modular workspace handler
        ws_handler = get_workspace(wt)
        if ws_handler:
            sig = inspect.signature(ws_handler.on_upload)
            if "table_data" in sig.parameters:
                analysis_results = await ws_handler.on_upload(
                    pages_data, full_text, chunks, chat.get("title") if chat else "Document",
                    table_data=structured_rows, row_meta=total_rows_meta
                )
            else:
                analysis_results = await ws_handler.on_upload(pages_data, full_text, chunks, chat.get("title") if chat else "Document")
            await repo.update_chat_analysis_results(chat_id, json.dumps(analysis_results))
            logger.info(f"Background analysis completed via {ws_handler.__class__.__name__} for chat {chat_id}.")

        await repo.update_chat_status(chat_id, "completed")
        logger.info(f"Background PDF processing completed successfully for chat {chat_id}.")

    try:
        if chat_repo is not None:
            await _execute_with_repo(chat_repo)
        else:
            factory = session_factory or async_session
            async with factory() as session:
                repo = SQLAlchemyChatRepository(session)
                await _execute_with_repo(repo)
    except Exception as e:
        logger.error(f"Failed background processing for chat {chat_id}: {e}")
        # Clean up any orphan Pinecone vectors written before the failure
        try:
            await vector_service.delete_index(chat_id)
            logger.info(f"Cleaned up orphan Pinecone vectors for failed chat {chat_id}.")
        except Exception as vec_err:
            logger.warning(f"Failed to clean up Pinecone namespace for {chat_id}: {vec_err}")

        try:
            if chat_repo is not None:
                await chat_repo.update_chat_status(chat_id, "failed")
            else:
                factory = session_factory or async_session
                async with factory() as session:
                    repo = SQLAlchemyChatRepository(session)
                    await repo.update_chat_status(chat_id, "failed")
        except Exception as status_err:
            logger.error(f"Failed to record failed status for chat {chat_id}: {status_err}")

def validate_file_magic_bytes(filename: str, content: bytes) -> None:
    """
    Validates file header magic bytes to prevent file extension spoofing attacks (SEC-03).
    Rejects disguised executables, binary blobs, and corrupted payloads.
    """
    fn_lower = filename.lower()

    # 1. PDF files must start with %PDF-
    if fn_lower.endswith(".pdf"):
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=400,
                detail=f"File '{filename}' declared as PDF but does not contain a valid %PDF- header."
            )

    # 2. Modern OpenXML Office files (DOCX, PPTX, XLSX) must start with PK\x03\x04
    elif fn_lower.endswith((".docx", ".pptx", ".xlsx")):
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=400,
                detail=f"File '{filename}' declared as an Office document but is not a valid zip archive."
            )

    # 3. Legacy Office documents (DOC, PPT, XLS) must start with OLE2 header or PK\x03\x04
    elif fn_lower.endswith((".doc", ".ppt", ".xls")):
        OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        if not (content.startswith(OLE2_MAGIC) or content.startswith(b"PK\x03\x04")):
            raise HTTPException(
                status_code=400,
                detail=f"File '{filename}' does not match expected OLE2/Compound binary document format."
            )

    # 4. Text and tabular formats (CSV, TXT, MD) must not contain binary null bytes
    elif fn_lower.endswith((".csv", ".txt", ".md")):
        if b"\x00" in content[:8192]:
            raise HTTPException(
                status_code=400,
                detail=f"File '{filename}' declared as text but contains binary/null bytes (possible disguised executable)."
            )

@router.post("/upload")
async def upload_chat(
    background_tasks: BackgroundTasks,
    workspace_type: str = "general-workspace",
    files: list[UploadFile] = File(...),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    vector_service: PineconeVectorService = Depends(get_vector_service),
    current_user: dict = Depends(get_current_user)
):
    valid_extensions = ('.pdf', '.docx', '.doc', '.pptx', '.ppt', '.xlsx', '.xls', '.csv', '.txt', '.md')
    for file in files:
        if not file.filename.lower().endswith(valid_extensions):
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format: {file.filename}. Supported formats are PDF, Word, PowerPoint, Excel, CSV, Text, and Markdown."
            )

    user_id = current_user["user_id"]
    # Check document cap per user (protect free tier 500 MB budget)
    user_doc_count = await chat_repo.count_user_chats(user_id)
    if user_doc_count >= settings.max_docs_per_user:
        raise HTTPException(
            status_code=400,
            detail=f"User document limit of {settings.max_docs_per_user} reached. Please delete old chats before uploading new documents."
        )

    file_payloads = []
    max_upload_bytes = settings.max_upload_mb * 1024 * 1024
    for file in files:
        content = await file.read()
        if len(content) > max_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File '{file.filename}' ({len(content) / (1024 * 1024):.1f} MB) exceeds maximum upload limit of {settings.max_upload_mb} MB."
            )
        # SEC-03: Validate file header magic bytes against spoofing
        validate_file_magic_bytes(file.filename, content)
        # Immediate zip-bomb check for any zip-based format or zip-magic payload
        if file.filename.lower().endswith(('.docx', '.pptx', '.xlsx')) or content.startswith(b"PK\x03\x04"):
            validate_zip_archive(content, file_type=file.filename)
        file_payloads.append((file.filename, content))

    # Strict validation directly against the 5 enum options
    try:
        wt = WorkspaceType.from_str(workspace_type)
    except ValueError as val_err:
        raise HTTPException(
            status_code=400,
            detail=str(val_err)
        )

    title = files[0].filename
    chat_id = await chat_repo.create_chat(title, workspace_type=wt.value, user_id=user_id)

    background_tasks.add_task(
        bg_process_pdf,
        chat_id=chat_id,
        file_payloads=file_payloads,
        vector_service=vector_service
    )

    return {
        "chat_id": chat_id,
        "title": title,
        "status": "processing"
    }
