import os
import io
import json
import logging
import uuid
import zipfile
from contextlib import AsyncExitStack
from typing import Optional, Any
import fitz
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, BackgroundTasks, Request
from fastapi.concurrency import run_in_threadpool

from backend.app.config.settings import settings
from backend.app.database.session import UploadClaim, UploadOwnershipLost, claim_upload, async_session
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository, UPLOAD_INTERRUPTED
from backend.app.services.vector_service import PineconeVectorService, get_shared_vector_service
from backend.app.services.parser_service import (
    DocumentExtractionError,
    UploadRefused,
    damaged_file,
    decode_text,
    extract_file_text,
    extract_spreadsheet_payload,
    shown_name,
    split_parent_child_by_page,
    validate_zip_archive,
)
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.services.ai_usage import track_ai_action
from backend.app.workspaces.registry import get_workspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.core.auth import get_current_user
from backend.app.core.dependencies import get_chat_repo, resolve_workspace_vector_service

logger = logging.getLogger(__name__)

router = APIRouter()

def get_vector_service() -> PineconeVectorService:
    return get_shared_vector_service()

async def upload_resources():
    async with AsyncExitStack() as resources:
        yield resources

async def bg_process_pdf(
    chat_id: str,
    file_payloads: list[tuple[str, bytes]],
    vector_service: Optional[PineconeVectorService],
    chat_repo: Optional[SQLAlchemyChatRepository] = None,
    session_factory: Any = None,
    claim: Optional[UploadClaim] = None,
):
    logger.info("Preparing files for chat %s", chat_id)

    async def _execute_with_repo(repo: SQLAlchemyChatRepository):
        chat = await repo.get_chat(chat_id, include_heavy=False)
        await repo.session.rollback()
        if not chat or chat["status"] != "processing":
            return
        raw_ws = chat["workspace_type"]
        try:
            wt = WorkspaceType.from_str(raw_ws)
        except ValueError:
            logger.warning("Unknown workspace type for chat %s, defaulting to general-workspace", chat_id)
            wt = WorkspaceType.GENERAL_WORKSPACE
        w_config = get_workspace_config(wt)

        structured_rows = None
        total_rows_meta = None
        upload_warnings = []
        if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
            row_limits = {'is_capped': False}
            table_sources = []
            pages_data, structured_rows, total_file_rows = await extract_spreadsheet_payload(file_payloads, upload_warnings, row_limits, table_sources)
            if len(table_sources) > 1:
                first_table = table_sources[0]
                first_label = f"{first_table['filename']} → {first_table['sheet']}" if first_table.get('sheet') else first_table['filename']
                if any(table['filename'] == first_table['filename'] and table['file_index'] != first_table['file_index'] for table in table_sources):
                    first_label = f"File {first_table['file_index']}: {first_label}"
                upload_warnings.insert(0, f"The overview covers {first_label[:140]} only. Ask about another file or sheet in chat.")
            total_rows_meta = {
                "total_rows": total_file_rows,
                "ingested_rows": len(structured_rows),
                "is_capped": row_limits['is_capped'],
                "tables": table_sources,
            }
        else:
            pages_data = await extract_file_text(file_payloads, upload_warnings)

        if claim:
            await claim.check()
        if not pages_data:
            logger.warning("No text found in the files for chat %s", chat_id)
            await repo.update_chat_status(chat_id, "failed")
            return

        full_text = "\n".join([page["text"] for page in pages_data])
        raw_text_to_store = full_text if wt == WorkspaceType.CONTRACT_AUDITOR else None
        if wt == WorkspaceType.INTERVIEW_SIMULATOR:
            chunks = [{"page": p["page"], "filename": p.get("filename", ""),
                       "source_id": p.get("source_id", ""), "parent": p["text"]}
                      for p in pages_data]
        else:
            if vector_service is None:
                raise RuntimeError("Indexed uploads require a vector service")
            chunks = split_parent_child_by_page(pages_data, w_config.ingestion)

        if not await repo.save_upload_document(chat_id, raw_text_to_store, chunks, structured_rows, settings.max_stored_bytes_per_chat):
            return
        if vector_service is not None and wt != WorkspaceType.INTERVIEW_SIMULATOR:
            vector_options = {"check_owner": claim.check} if claim and claim.session is not None else {}
            await vector_service.create_index(chat_id, chunks, **vector_options)

        ws_handler = get_workspace(wt)
        if ws_handler:
            async with track_ai_action(chat.get("user_id"), wt.value, "upload") as usage_context:
                analysis_results = await ws_handler.on_upload(
                    pages_data,
                    full_text,
                    chunks,
                    chat.get("title") if chat else "Document",
                    table_data=structured_rows,
                    row_meta=total_rows_meta,
                    vector_service=vector_service,
                )
            analysis_warnings = analysis_results.get("upload_warnings")
            if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.SPACED_LEARNING) and isinstance(analysis_warnings, list):
                upload_warnings = [warning for warning in analysis_warnings if isinstance(warning, str)] + upload_warnings
            if usage_context.get("quota_error"):
                upload_warnings.insert(0, "Part of the review was skipped. " + usage_context["quota_error"])
            if claim:
                await claim.check()
            if upload_warnings:
                analysis_results["upload_warnings"] = [w[:300] for w in upload_warnings[:100]]
                if len(upload_warnings) > 100:
                    analysis_results["upload_warnings"].append(f"{len(upload_warnings) - 100} more notes aren't shown.")
            await repo.update_chat_analysis_results(chat_id, json.dumps(analysis_results))

        if claim:
            await claim.check()
        await repo.update_chat_status(chat_id, "completed")
        logger.info("Files ready for chat %s", chat_id)

    try:
        if chat_repo is not None:
            await _execute_with_repo(chat_repo)
        else:
            factory = session_factory or async_session
            async with factory() as session:
                repo = SQLAlchemyChatRepository(session)
                await _execute_with_repo(repo)
    except UploadOwnershipLost:
        logger.warning("Upload ownership lost for %s; leaving recovery to the sweeper", chat_id)
    except Exception as e:
        logger.error("Failed background processing for chat %s (%s)", chat_id, type(e).__name__)
        failure_message = f"{e} Delete this chat and try again." if isinstance(e, DocumentExtractionError) else UPLOAD_INTERRUPTED
        if claim:
            try:
                if chat_repo is not None:
                    await chat_repo.session.rollback()
                await claim.check()
            except Exception:
                logger.warning("Could not confirm upload ownership for %s; leaving recovery to the sweeper", chat_id)
                return
        if vector_service is not None:
            try:
                await vector_service.delete_index(chat_id)
                logger.info(f"Cleaned up orphan Pinecone vectors for failed chat {chat_id}.")
            except Exception as vec_err:
                logger.warning("Failed to clean up Pinecone namespace for chat %s (%s)", chat_id, type(vec_err).__name__)

        try:
            if claim:
                await claim.check()
            if chat_repo is not None:
                await chat_repo.session.rollback()
                await chat_repo.fail_upload(chat_id, failure_message)
            else:
                factory = session_factory or async_session
                async with factory() as session:
                    repo = SQLAlchemyChatRepository(session)
                    await repo.fail_upload(chat_id, failure_message)
        except Exception as status_err:
            logger.error("Failed to record failed status for chat %s (%s)", chat_id, type(status_err).__name__)

ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.pptx', '.xlsx', '.csv', '.txt', '.md'}
MAX_PDF_PAGES = 100
MAX_ZIP_ENTRIES = 10_000
OFFICE_FILES = {'.docx': ('Word', 'word/'), '.pptx': ('PowerPoint', 'ppt/'), '.xlsx': ('Excel', 'xl/')}

def check_file_type(filename: str) -> str:
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRefused(400, f"{shown_name(filename)} isn't supported. Use PDF, .docx, .pptx, .xlsx, .csv, .txt or .md.")
    return ext

def validate_and_parse_upload(filename: str, content: bytes) -> None:
    name = shown_name(filename)
    if content.startswith(b"MZ") or content.startswith(b"\x7fELF"):
        raise UploadRefused(400, f"{name} is a program, not a document.")

    ext = check_file_type(filename)

    if ext == ".pdf":
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            try:
                if doc.needs_pass:
                    raise UploadRefused(400, f"{name} has a password. Remove it and try again.")
                page_count = len(doc)
                if page_count > MAX_PDF_PAGES:
                    raise UploadRefused(400, f"{name} has {page_count} pages. The limit is {MAX_PDF_PAGES}.")
                _ = doc[0].get_text()
            finally:
                doc.close()
        except HTTPException:
            raise
        except Exception:
            raise damaged_file(name, "PDF") from None

    elif ext in OFFICE_FILES:
        kind, folder = OFFICE_FILES[ext]
        if content.startswith(b"\xd0\xcf\x11\xe0"):
            raise UploadRefused(400, f"{name} has a password or an old format. Save it as a normal {ext} file.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                names = z.namelist()
            if len(names) > MAX_ZIP_ENTRIES:
                raise UploadRefused(400, f"{name} has too many parts. Try splitting it.")
            if "[Content_Types].xml" not in names or not any(n.startswith(folder) for n in names):
                raise damaged_file(name, kind)
            validate_zip_archive(content, name, kind)
        except HTTPException:
            raise
        except Exception:
            raise damaged_file(name, kind) from None

    else:
        try:
            decode_text(content)
        except UnicodeDecodeError:
            raise UploadRefused(400, f"{name} can't be read. Save it as UTF-8 text.") from None


@router.post("/upload")
async def upload_chat(
    request: Request,
    background_tasks: BackgroundTasks,
    workspace_type: str = "general-workspace",
    files: list[UploadFile] = File(...),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: dict = Depends(get_current_user),
    resources: AsyncExitStack = Depends(upload_resources, scope="request"),
):
    if len(files) > settings.max_upload_files:
        raise UploadRefused(413, f"Upload up to {settings.max_upload_files} files at a time.")

    for file in files:
        check_file_type(file.filename or "")

    user_id = current_user["user_id"]
    user_chat_count = await chat_repo.count_user_chats(user_id)
    if user_chat_count >= settings.max_docs_per_user:
        raise UploadRefused(400, f"You've reached the {settings.max_docs_per_user}-chat limit. Delete a chat first.")

    try:
        wt = WorkspaceType.from_str(workspace_type)
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))

    if wt == WorkspaceType.INTERVIEW_SIMULATOR and len(files) > 1:
        raise UploadRefused(400, "Add only your CV here. You can add the job advert on the next screen.")
    if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
        for file in files:
            if not (file.filename or "").lower().endswith((".xlsx", ".csv")):
                raise UploadRefused(400, f"{shown_name(file.filename or '')} isn't a spreadsheet. Use .xlsx or .csv here.")

    vector_service = await resolve_workspace_vector_service(request, wt.value, get_vector_service)
    file_payloads = []
    max_upload_bytes = settings.max_upload_mb * 1024 * 1024
    batch_bytes = 0
    CHUNK_SIZE = 1024 * 1024

    for file in files:
        raw_name = file.filename or "uploaded_file"
        clean_basename = os.path.basename(raw_name)

        chunks = []
        total_bytes = 0
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_upload_bytes:
                raise UploadRefused(413, f"{shown_name(raw_name)} is over the {settings.max_upload_mb} MB limit.")
            batch_bytes += len(chunk)
            if batch_bytes > settings.max_upload_batch_bytes:
                raise UploadRefused(413, f"These files are over {settings.max_upload_batch_bytes / (1024 * 1024):g} MB together. Upload fewer at once.")
            chunks.append(chunk)
        content = b"".join(chunks)

        await run_in_threadpool(validate_and_parse_upload, raw_name, content)

        file_payloads.append((clean_basename, content))

    title = os.path.basename(files[0].filename or "Document")
    chat_id = str(uuid.uuid4())
    await chat_repo.session.rollback()
    claim = await resources.enter_async_context(claim_upload(chat_id, chat_repo.session.bind, new_upload=True))
    if claim is None:
        raise UploadRefused(503, "Docent is busy. Try again in a moment.")
    owned_repo = SQLAlchemyChatRepository(claim.session) if claim.session is not None else None
    await (owned_repo or chat_repo).create_chat(title, workspace_type=wt.value, user_id=user_id, chat_id=chat_id)

    background_tasks.add_task(
        bg_process_pdf,
        chat_id=chat_id,
        file_payloads=file_payloads,
        vector_service=vector_service,
        chat_repo=owned_repo,
        claim=claim,
    )

    return {
        "chat_id": chat_id,
        "title": title,
        "status": "processing"
    }
