import re
import json
import logging
import asyncio
import copy
from datetime import datetime
from contextlib import aclosing, suppress
from typing import Optional, AsyncGenerator
from fastapi import APIRouter, HTTPException, Depends, Query, Request, status
from fastapi.responses import StreamingResponse

from backend.app.schemas.chat_schemas import Request_Format, Request_Delete, Request_Messages
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.services.vector_service import PineconeVectorService, get_shared_vector_service
from backend.app.services.llm_service import GroqLLMService
from backend.app.services.ai_usage import AIQuotaExceeded, track_ai_action
from backend.app.services.retrieval_service import RetrievalService
from backend.app.services.citation_service import label_contract_passages, resolve_answer_citations, strip_unmatched_page_markers
from backend.app.agents.orchestrator import chat_node
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.registry import get_workspace
from backend.app.workspaces.spreadsheet_analytics import get_cached_rows, sheet_page
from backend.app.workspaces.types import WorkspaceType
from backend.app.core.auth import get_current_user
from backend.app.core.dependencies import (
    get_chat_repo,
    get_authorized_chat,
    get_authorized_chat_metadata,
    resolve_workspace_vector_service,
)
from backend.app.services.history_service import (
    sanitize_error_message,
    build_cleaned_history
)

logger = logging.getLogger(__name__)
NO_MATCH_ANSWER = "I couldn't find relevant passages in the document sections searched. The information may still appear elsewhere in the document."
SEARCH_UNAVAILABLE = "Search is temporarily unavailable. Please try again."
SOURCE_ID_UNAVAILABLE = "Docent can't tell which page this came from. Upload the file again."

router = APIRouter()

_llm_service = None
_retrieval_service = RetrievalService()


def get_vector_service() -> PineconeVectorService:
    return get_shared_vector_service()

def get_llm_service() -> GroqLLMService:
    global _llm_service
    if _llm_service is None:
        _llm_service = GroqLLMService()
    return _llm_service


def extract_study_answer_status(answer: str) -> tuple[str, str | None]:
    tags = list(re.finditer(r'<answer_status\s*>(.*?)</answer_status\s*>', answer, re.IGNORECASE | re.DOTALL))
    starts = list(re.finditer(r'<answer_status\b', answer, re.IGNORECASE))
    status = None
    if len(tags) == 1 and len(starts) == 1:
        value = tags[0].group(1).strip().lower()
        if value in ('answered', 'partial', 'not_found'):
            status = value
    clean = re.sub(r'<answer_status\s*>.*?</answer_status\s*>', '', answer, flags=re.IGNORECASE | re.DOTALL)
    unclosed = re.search(r'<answer_status\b', clean, re.IGNORECASE)
    if unclosed:
        clean = clean[:unclosed.start()]
    else:
        lower = clean.lower()
        for index in range(len(clean)):
            suffix = lower[index:]
            if len(suffix) >= 2 and '<answer_status'.startswith(suffix):
                clean = clean[:index]
                break
    if not starts and clean == answer:
        status = 'answered'
    return clean.strip(), status


def validate_question_length(question: str, workspace_type: str | None) -> None:
    limit = 10_000 if workspace_type == WorkspaceType.INTERVIEW_SIMULATOR.value else 2_000
    if len(question) > limit:
        raise HTTPException(status_code=422, detail=f"Questions must be {limit:,} characters or fewer.")


ANALYSIS_CONFLICT = "Another request changed this chat. Please try again."


class _UsageStreamingResponse(StreamingResponse):
    def __init__(self, content, *, user_id: str, workspace_type: str):
        super().__init__(content, media_type="text/event-stream")
        self.user_id = user_id
        self.workspace_type = workspace_type

    async def stream_response(self, send):
        async with track_ai_action(self.user_id, self.workspace_type, "chat"):
            async with aclosing(self.body_iterator):
                await super().stream_response(send)


async def persist_postprocessed_analysis(chat_repo, req, chat, workspace, answer, payload):
    if workspace is None or not isinstance(payload, dict):
        return {}, False
    try:
        for _ in range(2):
            latest = await chat_repo.get_chat(req.chat_id, user_id=chat["user_id"], include_heavy=False)
            if latest is None:
                return {}, True
            previous = latest["analysis_results_json"]
            results = json.loads(previous) if previous else {}
            upload_warnings = copy.deepcopy(results.get("upload_warnings"))
            updated = await workspace.post_process_chat(req.question, answer, payload, results, req=req)
            if upload_warnings is not None:
                updated["upload_warnings"] = upload_warnings
            else:
                updated.pop("upload_warnings", None)
            if await chat_repo.save_analysis_if_current(req.chat_id, chat["user_id"], previous, json.dumps(updated)):
                return updated, False
    except Exception as exc:
        logger.error("Failed to save post-processed chat analysis (%s)", type(exc).__name__)
    return {}, True


@router.post("/chat")
async def pdf_chat(
    req: Request_Format,
    request: Request,
    chat: dict = Depends(get_authorized_chat),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    llm_service: GroqLLMService = Depends(get_llm_service),
):
    validate_question_length(req.question, chat.get("workspace_type"))
    vector_service = await resolve_workspace_vector_service(request, chat.get("workspace_type"), get_vector_service)
    if chat.get("status") == "processing":
        return {
            "answer": "Docent is still reading your file. Try again in a moment.",
            "sources": [],
            "token_count": 0,
            "citations": []
        }
    elif chat.get("status") == "failed":
        return {
            "answer": "Docent couldn't read this file. Delete this chat and try another copy.",
            "sources": [],
            "token_count": 0,
            "citations": []
        }

    raw_workspace = chat.get("workspace_type") or req.workspace_type or WorkspaceType.GENERAL_WORKSPACE.value
    try:
        wt = WorkspaceType.from_str(raw_workspace)
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    ws_handler = get_workspace(wt)

    if ws_handler:
        existing_results_json = chat.get("analysis_results_json")
        existing_results = json.loads(existing_results_json) if existing_results_json else {}
        saved_warnings = copy.deepcopy(existing_results.get("upload_warnings"))
        try:
            async with track_ai_action(chat["user_id"], wt.value, "chat"):
                custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req, chat_data=chat)
        except AIQuotaExceeded as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from None
        except Exception as exc:
            if getattr(exc, "status_code", None) == 429:
                raise HTTPException(status_code=429, detail=sanitize_error_message(exc)) from None
            raise
        if custom_res is not None:
            updated_res = existing_results
            if "_updated_results" in custom_res:
                updated_res = custom_res.pop("_updated_results")
                if saved_warnings is not None:
                    updated_res["upload_warnings"] = saved_warnings
                else:
                    updated_res.pop("upload_warnings", None)
                if not await chat_repo.save_analysis_if_current(req.chat_id, chat["user_id"], existing_results_json, json.dumps(updated_res)):
                    raise HTTPException(status_code=409, detail=ANALYSIS_CONFLICT)
            if not req.silent:
                await chat_repo.save_message(req.chat_id, "user", req.question, None)
                await chat_repo.save_message(
                    req.chat_id,
                    "assistant",
                    custom_res.get("answer", ""),
                    custom_res.get("token_count", 0),
                    citations_json=json.dumps(custom_res.get("citations", []))
                )
            if "analysis" not in custom_res:
                custom_res["analysis"] = ws_handler.get_public_metrics(updated_res)
            return custom_res

    retrieval_cfg = ws_handler.retrieval_config if ws_handler else get_workspace_config(wt.value).retrieval

    if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
        raw_context = ""
        context = ""
        citations = []
        search_meta = {"is_full_scan": False, "searched_pages": []}
    else:
        raw_context, citations, search_meta = await _retrieval_service.retrieve_context(
            chat_id=req.chat_id,
            question=req.question,
            page=req.page,
            chunks_json=chat.get("chunks_json"),
            vector_service=vector_service,
            config=retrieval_cfg,
            raw_text=chat.get("raw_text"),
            strict_evidence=wt == WorkspaceType.GENERAL_WORKSPACE,
        )
        if wt in (WorkspaceType.CONTRACT_AUDITOR, WorkspaceType.SPACED_LEARNING, WorkspaceType.INTERVIEW_SIMULATOR):
            raw_context, citations = label_contract_passages(raw_context, citations)
        context = ws_handler.format_untrusted_context(
            raw_context,
            searched_pages=search_meta.get("searched_pages", []),
            is_full_scan=search_meta.get("is_full_scan", False)
        ) if raw_context and ws_handler else raw_context
        if wt == WorkspaceType.INTERVIEW_SIMULATOR and not ws_handler.citation_context_complete(context):
            citations = []


    if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR) and search_meta.get("retrieval_status") == "ambiguous":
        raise HTTPException(status_code=409, detail=SOURCE_ID_UNAVAILABLE)

    if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.SPACED_LEARNING) and search_meta.get("retrieval_status") == "unavailable":
        raise HTTPException(status_code=503, detail=SEARCH_UNAVAILABLE)

    if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR) and search_meta.get("retrieval_status") == "no_match":
        if not req.silent:
            await chat_repo.save_message(req.chat_id, "user", req.question, None)
            await chat_repo.save_message(req.chat_id, "assistant", NO_MATCH_ANSWER, 0, citations_json="[]")
        return {"answer": NO_MATCH_ANSWER, "sources": [], "token_count": 0, "citations": [],
                "suggestions": [], "analysis": ws_handler.get_public_metrics(existing_results)}

    history = await chat_repo.load_recent_messages(req.chat_id)
    if not req.silent:
        await chat_repo.save_message(req.chat_id, "user", req.question, None)

    try:
        async with track_ai_action(chat["user_id"], wt.value, "chat"):
            state = {
                "context": context,
                "search_meta": search_meta,
                "question": req.question.strip(),
                "chat_id": req.chat_id,
                "llm_service": llm_service,
                "chat_repo": chat_repo,
                "prior_messages": history,
                "workspace_type": wt.value,
                "chat_data": chat
            }
            response = await chat_node(state)
    except Exception as e:
        logger.error("Chat workflow execution failed for chat %s (%s)", req.chat_id, type(e).__name__)
        if isinstance(e, AIQuotaExceeded) or getattr(e, "status_code", None) == 429:
            raise HTTPException(status_code=429, detail=sanitize_error_message(e)) from None
        if getattr(e, "status_code", None) == 413:
            raise HTTPException(status_code=502, detail=sanitize_error_message(e)) from None
        raise HTTPException(status_code=500, detail="Failed to generate AI response.")

    raw_answer = response["answer"]
    tool_payload = response.get("tool_payload")

    if wt == WorkspaceType.GENERAL_WORKSPACE:
        raw_answer, citations = resolve_answer_citations(raw_answer, citations)

    if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
        citations = state.get("row_sources", [])

    if tool_payload:
        clean_answer = raw_answer.strip()
        json_data = tool_payload
    elif ws_handler:
        clean_answer, json_data = ws_handler.extract_fallback_payload(raw_answer)
    else:
        clean_answer = raw_answer
        json_data = {}

    study_status = None
    if wt == WorkspaceType.SPACED_LEARNING:
        clean_answer, study_status = extract_study_answer_status(clean_answer)
        clean_answer, citations = resolve_answer_citations(clean_answer, citations)
        clean_answer = strip_unmatched_page_markers(clean_answer, citations)

    if wt in (WorkspaceType.INTERVIEW_SIMULATOR, WorkspaceType.CONTRACT_AUDITOR):
        clean_answer, citations = resolve_answer_citations(clean_answer, citations)
        clean_answer = strip_unmatched_page_markers(clean_answer, citations)

    study_supported = study_status in ('answered', 'partial') and bool(citations)
    if wt == WorkspaceType.SPACED_LEARNING and not study_supported:
        citations = []
        json_data = {}
        clean_answer = strip_unmatched_page_markers(clean_answer, [])

    if wt == WorkspaceType.CONTRACT_AUDITOR and search_meta.get("limited_full_scan"):
        clean_answer += "\n\nI only read part of this contract, so another section may say more."

    if not req.silent:
        await chat_repo.save_message(
            req.chat_id,
            "assistant",
            clean_answer,
            response["token_count"],
            citations_json=json.dumps(citations)
        )

    existing_results, analysis_failed = await persist_postprocessed_analysis(
        chat_repo, req, chat, ws_handler, "" if wt == WorkspaceType.SPACED_LEARNING and not study_supported else clean_answer, json_data
    )

    public_metrics = ws_handler.get_public_metrics(existing_results) if ws_handler else {}

    res_payload = {
        "answer": clean_answer,
        "sources": ["pdf"],
        "token_count": response["token_count"],
        "citations": citations,
        "suggestions": response.get("suggestions", []),
        "analysis": public_metrics
    }
    RESERVED_KEYS = {"answer", "sources", "token_count", "citations", "suggestions", "analysis", "tool_payload"}
    for k, v in public_metrics.items():
        if k not in RESERVED_KEYS:
            res_payload[k] = v
    if "tool_payload" in response:
        res_payload["tool_payload"] = response["tool_payload"]
    if analysis_failed:
        res_payload["analysis_warning"] = "Your latest changes couldn't be saved. Refresh the page and try again."

    return res_payload


class StreamingProseFilter:
    def __init__(self, extra_triggers=()):
        self.buffer = ""
        self.suppressing = False
        self.full_content = []
        self.extra_triggers = tuple(extra_triggers)
        self.TAG_TRIGGERS = [
            "<json_payload", "<json-payload", "<payload", "<json>",
            "### json payload", "### 1. json payload", "### 2. json payload"
        ] + list(extra_triggers)

    def process_chunk(self, chunk: str) -> str:
        self.full_content.append(chunk)
        if self.suppressing:
            return ""

        self.buffer += chunk
        lower_buf = self.buffer.lower()

        matching_tags = [tag for tag in self.TAG_TRIGGERS if tag in lower_buf]
        if matching_tags:
            self.suppressing = True
            earliest_idx = min(lower_buf.find(tag) for tag in matching_tags)
            visible = self.buffer[:earliest_idx]
            self.buffer = ""
            return visible

        if len(self.buffer) > 25:
            tail_has_potential = any(
                any(tag.startswith(self.buffer[i:].lower()) for tag in self.TAG_TRIGGERS)
                for i in range(max(0, len(self.buffer) - 20), len(self.buffer))
            )
            if not tail_has_potential:
                visible = self.buffer
                self.buffer = ""
                return visible
            else:
                visible = self.buffer[:-20]
                self.buffer = self.buffer[-20:]
                return visible

        return ""

    def flush_remaining(self) -> str:
        if self.suppressing:
            return ""
        lower_buf = self.buffer.lower()
        matching_tags = [tag for tag in self.TAG_TRIGGERS if tag in lower_buf]
        if matching_tags:
            earliest_idx = min(lower_buf.find(tag) for tag in matching_tags)
            return self.buffer[:earliest_idx]
        for index in range(len(self.buffer)):
            suffix = self.buffer[index:].lower()
            if any(tag.startswith(suffix) for tag in self.extra_triggers):
                return self.buffer[:index]
        return self.buffer

    def get_full_text(self) -> str:
        return "".join(self.full_content)


@router.post("/chat/stream")
async def pdf_chat_stream(
    req: Request_Format,
    request: Request,
    chat: dict = Depends(get_authorized_chat),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    llm_service: GroqLLMService = Depends(get_llm_service),
):
    validate_question_length(req.question, chat.get("workspace_type"))
    vector_service = await resolve_workspace_vector_service(request, chat.get("workspace_type"), get_vector_service)

    async def sse_generator() -> AsyncGenerator[str, None]:
        if chat.get("status") == "processing":
            yield f"data: {json.dumps({'type': 'token', 'content': 'Docent is still reading your file. Try again in a moment.'})}\n\n"
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
            yield f"data: {json.dumps({'type': 'analysis', 'analysis': {}})}\n\n"
            yield "data: [DONE]\n\n"
            return
        elif chat.get("status") == "failed":
            yield f"data: {json.dumps({'type': 'token', 'content': "Docent couldn't read this file. Delete this chat and try another copy."})}\n\n"
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
            yield f"data: {json.dumps({'type': 'analysis', 'analysis': {}})}\n\n"
            yield "data: [DONE]\n\n"
            return

        raw_workspace = chat.get("workspace_type") or req.workspace_type or WorkspaceType.GENERAL_WORKSPACE.value
        try:
            wt = WorkspaceType.from_str(raw_workspace)
        except ValueError as val_err:
            err_msg = sanitize_error_message(val_err)
            yield f"data: {json.dumps({'type': 'error', 'error': err_msg})}\n\n"
            yield "data: [DONE]\n\n"
            return

        ws_handler = get_workspace(wt)

        if ws_handler:
            existing_results_json = chat.get("analysis_results_json")
            existing_results = json.loads(existing_results_json) if existing_results_json else {}
            saved_warnings = copy.deepcopy(existing_results.get("upload_warnings"))
            custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req, chat_data=chat)

            if custom_res is not None:
                updated_res = existing_results
                if "_updated_results" in custom_res:
                    updated_res = custom_res.pop("_updated_results")
                    if saved_warnings is not None:
                        updated_res["upload_warnings"] = saved_warnings
                    else:
                        updated_res.pop("upload_warnings", None)
                    if not await chat_repo.save_analysis_if_current(req.chat_id, chat["user_id"], existing_results_json, json.dumps(updated_res)):
                        yield f"data: {json.dumps({'type': 'error', 'error': ANALYSIS_CONFLICT})}\n\n"
                        yield "data: [DONE]\n\n"
                        return
                if not req.silent:
                    await chat_repo.save_message(req.chat_id, "user", req.question, None)
                    await chat_repo.save_message(
                        req.chat_id,
                        "assistant",
                        custom_res.get("answer", ""),
                        custom_res.get("token_count", 0),
                        citations_json=json.dumps(custom_res.get("citations", []))
                    )
                public_metrics = ws_handler.get_public_metrics(updated_res)
                if "analysis" not in custom_res:
                    custom_res["analysis"] = public_metrics

                yield f"data: {json.dumps({'type': 'citations', 'citations': custom_res.get('citations', [])})}\n\n"
                if custom_res.get("answer"):
                    yield f"data: {json.dumps({'type': 'token', 'content': custom_res.get('answer')})}\n\n"
                yield f"data: {json.dumps({'type': 'analysis', 'analysis': public_metrics})}\n\n"
                yield "data: [DONE]\n\n"
                return

        retrieval_cfg = ws_handler.retrieval_config if ws_handler else get_workspace_config(wt.value).retrieval

        if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
            raw_context = ""
            context = ""
            citations = []
            search_meta = {"is_full_scan": False, "searched_pages": []}
        else:
            raw_context, citations, search_meta = await _retrieval_service.retrieve_context(
                chat_id=req.chat_id,
                question=req.question,
                page=req.page,
                chunks_json=chat.get("chunks_json"),
                vector_service=vector_service,
                config=retrieval_cfg,
                raw_text=chat.get("raw_text"),
                strict_evidence=wt == WorkspaceType.GENERAL_WORKSPACE,
            )
            if wt in (WorkspaceType.CONTRACT_AUDITOR, WorkspaceType.SPACED_LEARNING, WorkspaceType.INTERVIEW_SIMULATOR):
                raw_context, citations = label_contract_passages(raw_context, citations)
            context = ws_handler.format_untrusted_context(
                raw_context,
                searched_pages=search_meta.get("searched_pages", []),
                is_full_scan=search_meta.get("is_full_scan", False)
            ) if raw_context and ws_handler else raw_context
            if wt == WorkspaceType.INTERVIEW_SIMULATOR and not ws_handler.citation_context_complete(context):
                citations = []

        if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR) and search_meta.get("retrieval_status") == "ambiguous":
            yield f"data: {json.dumps({'type': 'error', 'error': SOURCE_ID_UNAVAILABLE})}\n\n"
            yield "data: [DONE]\n\n"
            return

        if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.SPACED_LEARNING) and search_meta.get("retrieval_status") == "unavailable":
            yield f"data: {json.dumps({'type': 'error', 'error': SEARCH_UNAVAILABLE})}\n\n"
            yield "data: [DONE]\n\n"
            return

        if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR) and search_meta.get("retrieval_status") == "no_match":
            if not req.silent:
                await chat_repo.save_message(req.chat_id, "user", req.question, None)
                await chat_repo.save_message(req.chat_id, "assistant", NO_MATCH_ANSWER, 0, citations_json="[]")
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'content': NO_MATCH_ANSWER})}\n\n"
            yield f"data: {json.dumps({'type': 'analysis', 'analysis': ws_handler.get_public_metrics(existing_results)})}\n\n"
            yield "data: [DONE]\n\n"
            return

        if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
            citations = []
        initial_citations = [] if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR, WorkspaceType.CONTRACT_AUDITOR, WorkspaceType.SPACED_LEARNING) else citations
        yield f"data: {json.dumps({'type': 'citations', 'citations': initial_citations})}\n\n"

        history = await chat_repo.load_recent_messages(req.chat_id)
        if not req.silent:
            await chat_repo.save_message(req.chat_id, "user", req.question, None)

        history_text = build_cleaned_history(history, max_items=10)

        state = {
            "chat_id": req.chat_id,
            "context": context,
            "search_meta": search_meta,
            "question": req.question.strip(),
            "llm_service": llm_service,
            "chat_repo": chat_repo,
            "workspace_type": wt.value,
            "chat_data": chat
        }

        extra_triggers = ("<citation_ids", "<answer_status") if wt == WorkspaceType.SPACED_LEARNING else ("<citation_ids",) if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.CONTRACT_AUDITOR, WorkspaceType.INTERVIEW_SIMULATOR) else ()
        prose_filter = StreamingProseFilter(extra_triggers=extra_triggers)
        streamed_parts = []
        try:
            async for chunk in ws_handler.stream_chat(state, history_text):
                safe_text = prose_filter.process_chunk(chunk)
                if safe_text:
                    if wt == WorkspaceType.GENERAL_WORKSPACE and not streamed_parts:
                        safe_text = safe_text.lstrip()
                    if not safe_text:
                        continue
                    streamed_parts.append(safe_text)
                    yield f"data: {json.dumps({'type': 'token', 'content': safe_text})}\n\n"

            trailing = prose_filter.flush_remaining()
            if trailing:
                if wt == WorkspaceType.GENERAL_WORKSPACE and not streamed_parts:
                    trailing = trailing.lstrip()
            if trailing:
                streamed_parts.append(trailing)
                yield f"data: {json.dumps({'type': 'token', 'content': trailing})}\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            logger.warning(f"Client disconnected during streaming for chat_id={req.chat_id}")
            if not req.silent:
                saved_text = "".join(streamed_parts).strip()
                if saved_text:
                    try:
                        await asyncio.shield(chat_repo.save_message(
                            req.chat_id,
                            "assistant",
                            saved_text,
                            len(saved_text.split()),
                            citations_json=json.dumps([] if wt in (WorkspaceType.GENERAL_WORKSPACE, WorkspaceType.INTERVIEW_SIMULATOR, WorkspaceType.SPACED_LEARNING, WorkspaceType.CONTRACT_AUDITOR) else citations),
                            status="disconnected"
                        ))
                    except Exception as shield_err:
                        logger.error("Failed to save interrupted message for chat %s (%s)", req.chat_id, type(shield_err).__name__)
            raise
        except Exception as stream_err:
            logger.error("Stream generation error for chat %s (%s)", req.chat_id, type(stream_err).__name__)
            err_msg = sanitize_error_message(stream_err)
            saved_text = "".join(streamed_parts).strip()
            if not req.silent:
                if saved_text:
                    await chat_repo.save_message(
                        req.chat_id,
                        "assistant",
                        saved_text,
                        len(saved_text.split()),
                        citations_json=json.dumps([]),
                        status="interrupted"
                    )
            if saved_text:
                yield f"data: {json.dumps({'type': 'final', 'content': saved_text})}\n\n"
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
            yield f"data: {json.dumps({'type': 'error', 'error': err_msg})}\n\n"
            yield "data: [DONE]\n\n"
            return

        full_raw = prose_filter.get_full_text()
        if wt == WorkspaceType.SPREADSHEET_ANALYTICS:
            citations = state.get("row_sources", [])
        if wt == WorkspaceType.GENERAL_WORKSPACE:
            full_raw, citations = resolve_answer_citations(full_raw, citations)
        if ws_handler:
            clean_answer, json_data = ws_handler.extract_fallback_payload(full_raw)
        else:
            clean_answer = full_raw
            json_data = {}

        study_status = None
        if wt == WorkspaceType.SPACED_LEARNING:
            clean_answer, study_status = extract_study_answer_status(clean_answer)
            clean_answer, citations = resolve_answer_citations(clean_answer, citations)
            clean_answer = strip_unmatched_page_markers(clean_answer, citations)

        if wt in (WorkspaceType.INTERVIEW_SIMULATOR, WorkspaceType.CONTRACT_AUDITOR):
            clean_answer, citations = resolve_answer_citations(clean_answer, citations)
            clean_answer = strip_unmatched_page_markers(clean_answer, citations)

        if not clean_answer.strip():
            clean_answer = "Docent couldn't answer that. Try asking in another way."
            citations = []

        study_supported = study_status in ('answered', 'partial') and bool(citations)
        if wt == WorkspaceType.SPACED_LEARNING and not study_supported:
            citations = []
            json_data = {}
            clean_answer = strip_unmatched_page_markers(clean_answer, [])
        if wt == WorkspaceType.CONTRACT_AUDITOR and search_meta.get("limited_full_scan"):
            clean_answer += "\n\nI only read part of this contract, so another section may say more."
        if not req.silent:
            if clean_answer and clean_answer.strip():
                await chat_repo.save_message(
                    req.chat_id,
                    "assistant",
                    clean_answer,
                    len(full_raw.split()),
                    citations_json=json.dumps(citations),
                    status="complete"
                )

        yield f"data: {json.dumps({'type': 'final', 'content': clean_answer})}\n\n"
        yield f"data: {json.dumps({'type': 'citations', 'citations': citations})}\n\n"

        existing_results, analysis_failed = await persist_postprocessed_analysis(
            chat_repo, req, chat, ws_handler, "" if wt == WorkspaceType.SPACED_LEARNING and not study_supported else clean_answer, json_data
        )
        if analysis_failed:
            message = "Your latest changes couldn't be saved. Refresh the page and try again."
            yield f"data: {json.dumps({'type': 'error', 'error': message})}\n\n"
        else:
            public_metrics = ws_handler.get_public_metrics(existing_results) if ws_handler else {}
            yield f"data: {json.dumps({'type': 'analysis', 'analysis': public_metrics})}\n\n"
        yield "data: [DONE]\n\n"

    async def guarded_stream() -> AsyncGenerator[str, None]:
        source = sse_generator()
        pending = None
        try:
            while True:
                pending = asyncio.create_task(anext(source))
                while not pending.done():
                    finished, _ = await asyncio.wait({pending}, timeout=15)
                    if not finished:
                        yield ": heartbeat\n\n"
                try:
                    event = pending.result()
                except StopAsyncIteration:
                    break
                pending = None
                yield event
        except Exception as exc:
            logger.error("Chat stream failed for chat %s (%s)", req.chat_id, type(exc).__name__)
            yield f"data: {json.dumps({'type': 'error', 'error': sanitize_error_message(exc)})}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
                with suppress(asyncio.CancelledError):
                    await pending
            await source.aclose()

    return _UsageStreamingResponse(
        guarded_stream(), user_id=chat["user_id"], workspace_type=chat["workspace_type"]
    )


@router.post("/messages")
async def get_messages(
    req: Request_Messages,
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
):
    messages = await chat_repo.load_messages(req.chat_id)
    return {"messages": messages}


@router.get("/chats")
async def get_chats(
    workspace_type: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    before_created_at: Optional[datetime] = None,
    before_id: Optional[str] = Query(None, max_length=36),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: dict = Depends(get_current_user)
):
    target_ws = None
    if workspace_type:
        try:
            wt = WorkspaceType.from_str(workspace_type)
            target_ws = wt.value
        except ValueError as val_err:
            raise HTTPException(status_code=400, detail=str(val_err))
    if (before_created_at is None) != (before_id is None):
        raise HTTPException(status_code=422, detail="Both pagination cursor fields are required.")
    chats = await chat_repo.load_chats(workspace_type=target_ws, user_id=current_user["user_id"], limit=limit, before_created_at=before_created_at, before_id=before_id)
    return {"chats": chats}


@router.get("/chats/status")
async def get_chat_statuses(
    workspace_type: str,
    chat_id: list[str] = Query(..., min_length=1, max_length=100),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: dict = Depends(get_current_user),
):
    try:
        target_ws = WorkspaceType.from_str(workspace_type).value
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    if any(len(item) > 36 for item in chat_id):
        raise HTTPException(status_code=422, detail="Invalid chat identifier.")
    return {"chats": await chat_repo.load_chat_statuses(current_user["user_id"], target_ws, chat_id)}


@router.get("/chats/{chat_id}")
async def get_chat_detail(
    workspace_type: str,
    chat: dict = Depends(get_authorized_chat_metadata),
):
    if chat["workspace_type"] != workspace_type:
        raise HTTPException(status_code=404, detail="This chat isn't available.")
    return {"chat": {key: chat[key] for key in ("chat_id", "title", "status", "workspace_type", "analysis_results_json")}}


@router.get("/chats/{chat_id}/rows")
async def get_sheet_rows(
    chat_id: str,
    table: int = Query(0, ge=0),
    offset: int = Query(0, ge=0),
    row: Optional[int] = Query(None, ge=1),
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
):
    not_found = HTTPException(status_code=404, detail="This sheet isn't available.")
    if chat["workspace_type"] != WorkspaceType.SPREADSHEET_ANALYTICS.value or chat["status"] != "completed":
        raise not_found
    rows = await get_cached_rows(chat_id, {})
    if not rows:
        rows = await get_cached_rows(chat_id, await chat_repo.get_chat(chat_id, user_id=chat["user_id"]))
    row_meta = json.loads(chat["analysis_results_json"] or "{}").get("row_meta") or {}
    page = sheet_page(rows, row_meta, table, offset, row)
    if page is None:
        raise not_found
    return page


@router.delete("/delete")
async def chat_delete(
    req: Request_Delete,
    request: Request,
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    current_user: dict = Depends(get_current_user)
):
    if chat.get("status") == "processing":
        raise HTTPException(status_code=409, detail="This upload is still processing. Try deleting it again when it finishes.")
    raw_ws = chat.get("workspace_type")
    try:
        vector_service = await resolve_workspace_vector_service(request, raw_ws, get_vector_service)
        if vector_service is not None:
            await vector_service.delete_index(req.chat_id)
    except Exception as exc:
        logger.warning("Pinecone cleanup failed for chat %s (%s)", req.chat_id, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not finish deleting this chat. Please try again.",
        ) from None

    await chat_repo.delete_chat(req.chat_id, user_id=current_user["user_id"])
    if raw_ws:
        try:
            ws_handler = get_workspace(raw_ws)
            if ws_handler:
                await ws_handler.on_delete(req.chat_id)
        except Exception as del_err:
            logger.warning("Workspace deletion hook failed for chat %s (%s)", req.chat_id, type(del_err).__name__)
    return {"success": True}


@router.post("/chats/{chat_id}/clipboard")
async def save_clipboard_items(
    chat_id: str,
    payload: dict,
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo)
):
    items = payload.get("items", [])
    if not isinstance(items, list) or len(items) > 50:
        raise HTTPException(status_code=422, detail="You can pin up to 50 answers.")
    if any(len(json.dumps(item, ensure_ascii=False, separators=(",", ":"))) > 10_000 for item in items):
        raise HTTPException(status_code=422, detail="A pinned answer can have up to 10,000 characters.")

    results_json = chat.get("analysis_results_json")
    results = json.loads(results_json) if results_json else {}
    results["pinned_responses"] = items

    if not await chat_repo.save_analysis_if_current(chat_id, chat["user_id"], results_json, json.dumps(results)):
        raise HTTPException(status_code=409, detail=ANALYSIS_CONFLICT)

    return {"success": True, "pinned_responses": results["pinned_responses"]}
