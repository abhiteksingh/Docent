import os
import io
import json
import uuid
import logging
import zipfile
from pathlib import Path
from typing import Optional, Any
import fitz  # PyMuPDF
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, BackgroundTasks
from fastapi.responses import FileResponse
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

ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.pptx', '.xlsx', '.csv', '.txt', '.md'}
MAX_PDF_PAGES = 100
MAX_ZIP_ENTRIES = 10_000
MAX_DECOMPRESSED_TOTAL_BYTES = 50 * 1024 * 1024       # 50 MB
MAX_DECOMPRESSED_FILE_BYTES = 20 * 1024 * 1024        # 20 MB
MAX_ZIP_COMPRESSION_RATIO = 100.0                      # 100:1

UPLOAD_STORAGE_DIR = Path(__file__).resolve().parent.parent.parent / "storage" / "uploads"
UPLOAD_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


def validate_and_parse_upload(filename: str, content: bytes) -> None:
    """
    Reworked SEC-03 upload validation: parse-based validation plus hard limits.
    Rejects spoofed extensions, executables, corrupted files, and zip bombs.
    """
    # Reject known binary executables unconditionally
    if content.startswith(b"MZ") or content.startswith(b"\x7fELF"):
        raise HTTPException(
            status_code=400,
            detail=f"File '{filename}' rejected: executable / binary payload detected."
        )

    clean_name = os.path.basename(filename or "")
    _, ext = os.path.splitext(clean_name)
    ext = ext.lower()

    if not ext or ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file extension '{ext}' for file '{filename}'. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )

    # 1. PDF Validation: parse with PyMuPDF (fitz)
    if ext == ".pdf":
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            try:
                page_count = len(doc)
                if page_count == 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"PDF file '{filename}' has 0 pages or invalid structure."
                    )
                if page_count > MAX_PDF_PAGES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"PDF file '{filename}' exceeds maximum limit of {MAX_PDF_PAGES} pages."
                    )
                # Touch first page to verify stream integrity
                _ = doc[0].get_text()
            finally:
                doc.close()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid or corrupted PDF file '{filename}': {e}"
            )

    # 2. Modern OpenXML (DOCX, PPTX, XLSX): zipfile structure & zip-bomb check
    elif ext in {".docx", ".pptx", ".xlsx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                entries = z.infolist()
                if len(entries) > MAX_ZIP_ENTRIES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Archive file count ({len(entries)}) exceeds safe threshold of {MAX_ZIP_ENTRIES}."
                    )
                total_unpacked = 0
                compressed_size = len(content)
                for info in entries:
                    if info.file_size > MAX_DECOMPRESSED_FILE_BYTES:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Single entry inside archive exceeds maximum {MAX_DECOMPRESSED_FILE_BYTES // (1024 * 1024)} MB limit."
                        )
                    total_unpacked += info.file_size
                    if total_unpacked > MAX_DECOMPRESSED_TOTAL_BYTES:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Decompressed archive size exceeds {MAX_DECOMPRESSED_TOTAL_BYTES // (1024 * 1024)} MB limit."
                        )
                if compressed_size > 0:
                    ratio = total_unpacked / compressed_size
                    if total_unpacked > 1 * 1024 * 1024 and ratio > MAX_ZIP_COMPRESSION_RATIO:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Compression ratio ({ratio:.1f}:1) exceeds safe threshold of {int(MAX_ZIP_COMPRESSION_RATIO)}:1 (possible zip bomb)."
                        )

                names = set(z.namelist())
                if "[Content_Types].xml" not in names:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Office document '{filename}' is missing required '[Content_Types].xml'."
                    )

                if ext == ".docx":
                    if not any(n.startswith("word/") for n in names):
                        raise HTTPException(
                            status_code=400,
                            detail=f"Word document '{filename}' is missing 'word/' directory entries."
                        )
                elif ext == ".pptx":
                    if not any(n.startswith("ppt/") for n in names):
                        raise HTTPException(
                            status_code=400,
                            detail=f"PowerPoint presentation '{filename}' is missing 'ppt/' directory entries."
                        )
                elif ext == ".xlsx":
                    if not any(n.startswith("xl/") for n in names):
                        raise HTTPException(
                            status_code=400,
                            detail=f"Excel spreadsheet '{filename}' is missing 'xl/' directory entries."
                        )
        except HTTPException:
            raise
        except zipfile.BadZipFile:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid or corrupted zip archive for '{filename}'."
            )
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"Failed to parse archive '{filename}': {e}"
            )

    # 3. Plaintext / CSV / Markdown: decode UTF-8 or UTF-16 BOM
    elif ext in {".csv", ".txt", ".md"}:
        try:
            if content.startswith((b"\xff\xfe", b"\xfe\xff")):
                _ = content.decode("utf-16")
            else:
                _ = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail=f"File '{filename}' declared as text/csv/md failed UTF-8 / UTF-16 decode validation."
            )


# Backward compatibility alias for internal imports
validate_file_magic_bytes = validate_and_parse_upload


def create_safe_file_response(file_path: Path, download_filename: str) -> FileResponse:
    """Safe serving helper with attachment disposition and nosniff headers."""
    safe_name = os.path.basename(download_filename)
    return FileResponse(
        path=str(file_path),
        filename=safe_name,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
        }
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
    # Extension validation against strict allowlist before streaming
    for file in files:
        raw_name = file.filename or ""
        clean_basename = os.path.basename(raw_name)
        _, ext = os.path.splitext(clean_basename)
        ext = ext.lower()
        if not ext or ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file extension '{ext}' for file '{raw_name}'. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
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
    CHUNK_SIZE = 1024 * 1024  # 1 MB chunk

    for file in files:
        raw_name = file.filename or "uploaded_file"
        clean_basename = os.path.basename(raw_name)
        _, ext = os.path.splitext(clean_basename)
        ext = ext.lower()

        # Enforce max file size while streaming upload in chunks (not after reading entire body)
        chunks = []
        total_bytes = 0
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_upload_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"File '{raw_name}' exceeds maximum upload limit of {settings.max_upload_mb} MB."
                )
            chunks.append(chunk)
        content = b"".join(chunks)

        # Parse-or-reject validation per file type
        validate_and_parse_upload(raw_name, content)

        # Safe storage under generated UUID (never client filename to block path traversal)
        file_uuid = uuid.uuid4()
        safe_disk_filename = f"{file_uuid}{ext}"
        safe_disk_path = UPLOAD_STORAGE_DIR / safe_disk_filename
        with open(safe_disk_path, "wb") as f_out:
            f_out.write(content)

        file_payloads.append((clean_basename, content))

    # Strict validation directly against the 5 enum options
    try:
        wt = WorkspaceType.from_str(workspace_type)
    except ValueError as val_err:
        raise HTTPException(
            status_code=400,
            detail=str(val_err)
        )

    title = os.path.basename(files[0].filename or "Document")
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


@router.get("/download/{file_uuid}")
async def download_file(file_uuid: str, current_user: dict = Depends(get_current_user)):
    """Safe serving endpoint preventing directory traversal with nosniff and attachment headers."""
    safe_uuid = os.path.basename(file_uuid)
    matched = list(UPLOAD_STORAGE_DIR.glob(f"{safe_uuid}.*"))
    if not matched:
        exact = UPLOAD_STORAGE_DIR / safe_uuid
        if exact.is_file():
            matched = [exact]
    if not matched:
        raise HTTPException(status_code=404, detail="File not found")

    file_path = matched[0]
    return create_safe_file_response(file_path, file_path.name)
