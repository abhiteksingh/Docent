import re
import os
import json
import logging
import inspect
import asyncio
from typing import Optional, AsyncGenerator
from fastapi import APIRouter, HTTPException, Depends, Header, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.schemas.chat_schemas import Request_Format, Request_Delete, Request_Messages
from backend.app.database.session import get_db
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository
from backend.app.services.vector_service import PineconeVectorService
from backend.app.services.llm_service import GroqLLMService
from backend.app.services.retrieval_service import RetrievalService
from backend.app.agents.orchestrator import chat_node
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.registry import get_workspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.database.locks import get_chat_lock, release_chat_lock
from backend.app.core.auth import get_current_user
from backend.app.core.dependencies import get_authorized_chat, get_authorized_chat_metadata
from backend.app.services.history_service import (
    sanitize_error_message,
    build_cleaned_history,
    build_cleaned_history_messages
)

logger = logging.getLogger(__name__)

router = APIRouter()

# Instantiate services lazily
_vector_service = None
_llm_service = None
_retrieval_service = RetrievalService()


def get_vector_service() -> PineconeVectorService:
    global _vector_service
    if _vector_service is None:
        _vector_service = PineconeVectorService()
    return _vector_service

def get_llm_service() -> GroqLLMService:
    global _llm_service
    if _llm_service is None:
        _llm_service = GroqLLMService()
    return _llm_service

def get_chat_repo(db: AsyncSession = Depends(get_db)) -> SQLAlchemyChatRepository:
    return SQLAlchemyChatRepository(db)


CONVERSATIONAL_QUERIES = {
    "hi", "hello", "hey", "hola", "greetings", "howdy", "hiya", "sup",
    "good morning", "good afternoon", "good evening", "good day",
    "thanks", "thank you", "thx", "thank you so much", "thanks a lot",
    "who are you", "what can you do", "what are you", "help",
    "how are you", "how are you doing", "hows it going",
    "bye", "goodbye", "see you", "see ya", "talk to you later"
}

def is_conversational_query(question: str) -> bool:
    if not question:
        return False
    # Strip all punctuation and normalize
    cleaned = re.sub(r"[^\w\s]", "", question.strip().lower()).strip()
    words = cleaned.split()
    # Safety check: if more than 6 words, do not treat as pure conversational greeting
    if len(words) == 0 or len(words) > 6:
        return False
    # Strip bot name if addressed (e.g. "hey docent" -> "hey")
    normalized = re.sub(r"\bdocent\b", "", cleaned).strip()
    return normalized in CONVERSATIONAL_QUERIES


def is_negative_or_irrelevant_response(answer: str) -> bool:
    if not answer:
        return False
    lower_ans = answer.lower()
    negative_patterns = [
        r"does not contain (any )?information",
        r"do not contain (any )?information",
        r"not mentioned in the (provided |uploaded )?document",
        r"not mentioned in the context",
        r"no mention of .* in the (provided |uploaded )?document",
        r"no information (about|regarding|on) .* in the",
        r"not found in the (provided |uploaded )?document",
        r"not covered (in|by) the (provided |uploaded )?document",
        r"not covered here",
        r"not provided in the (provided |uploaded )?document",
        r"not provided in the context",
        r"i don'?t see (that|any mention|anything) in the document",
        r"i do not see (that|any mention|anything) in the document",
        r"unable to find (any |that )?information in the",
        r"document does not (discuss|mention|contain|state)",
        r"context does not (discuss|mention|contain|state)",
        # Conversational greeting response patterns (safety net)
        r"^(hello|hi|hey)[!.,]? (how can i assist|how may i help|how can i help)",
        r"^i am (doing well|great|here to help)",
        r"^welcome!? how can i assist"
    ]
    for pattern in negative_patterns:
        if re.search(pattern, lower_ans):
            return True
    return False


@router.post("/chat")
async def pdf_chat(
    req: Request_Format,
    chat: dict = Depends(get_authorized_chat),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    vector_service: PineconeVectorService = Depends(get_vector_service),
    llm_service: GroqLLMService = Depends(get_llm_service),
):
    if chat.get("status") == "processing":
        return {
            "answer": "I am still reading and indexing your document. Please wait a moment.",
            "sources": [],
            "token_count": 0,
            "citations": []
        }
    elif chat.get("status") == "failed":
        return {
            "answer": "Failed to extract text from the document. Please delete this chat and upload a valid PDF.",
            "sources": [],
            "token_count": 0,
            "citations": []
        }

    # Lookup configuration strategy from workspace handler or fallback registry
    raw_workspace = chat.get("workspace_type") or req.workspace_type or WorkspaceType.GENERAL_WORKSPACE.value
    try:
        wt = WorkspaceType.from_str(raw_workspace)
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    ws_handler = get_workspace(wt)

    # 1. Check for workspace custom interactive commands (e.g. /review, /set_exam_date)
    if ws_handler:
        existing_results_json = chat.get("analysis_results_json")
        existing_results = json.loads(existing_results_json) if existing_results_json else {}
        sig = inspect.signature(ws_handler.handle_custom_command)
        if "chat_data" in sig.parameters:
            custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req, chat_data=chat)
        else:
            custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req)
        if custom_res is not None:
            if not req.silent:
                await chat_repo.save_message(req.chat_id, "user", req.question, None)
                await chat_repo.save_message(
                    req.chat_id,
                    "assistant",
                    custom_res.get("answer", ""),
                    custom_res.get("token_count", 0),
                    citations_json=json.dumps(custom_res.get("citations", []))
                )
            updated_res = existing_results
            if "_updated_results" in custom_res:
                updated_res = custom_res.pop("_updated_results")
                chat_lock = await get_chat_lock(req.chat_id)
                async with chat_lock:
                    await chat_repo.update_chat_analysis_results(req.chat_id, json.dumps(updated_res))
            if "analysis" not in custom_res:
                custom_res["analysis"] = ws_handler.get_public_metrics(updated_res)
            return custom_res

    retrieval_cfg = ws_handler.retrieval_config if ws_handler else get_workspace_config(wt.value).retrieval

    if is_conversational_query(req.question):
        raw_context = ""
        context = ""
        citations = []
        search_meta = {"is_full_scan": False, "searched_pages": [], "searched_passages_summary": ""}
    else:
        # Retrieve contexts using modular RetrievalService and resolved config
        raw_context, citations, search_meta = await _retrieval_service.retrieve_context(
            chat_id=req.chat_id,
            question=req.question,
            page=req.page,
            chunks_json=chat.get("chunks_json"),
            vector_service=vector_service,
            config=retrieval_cfg,
            raw_text=chat.get("raw_text")
        )
        # Encapsulate context in XML untrusted boundaries with scan metadata
        context = ws_handler.format_untrusted_context(
            raw_context,
            searched_pages=search_meta.get("searched_pages", []),
            is_full_scan=search_meta.get("is_full_scan", False)
        ) if raw_context and ws_handler else raw_context


    if not req.silent:
        await chat_repo.save_message(req.chat_id, "user", req.question, None)

    # Execute Chat Node directly
    try:
        response = await chat_node({
            "context": context,
            "raw_context": raw_context,
            "search_meta": search_meta,
            "question": req.question.strip(),
            "chat_id": req.chat_id,
            "llm_service": llm_service,
            "chat_repo": chat_repo,
            "workspace_type": wt.value,
            "chat_data": chat
        })
    except Exception as e:
        logger.error(f"Chat workflow execution failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to generate AI response.")

    raw_answer = response["answer"]
    tool_payload = response.get("tool_payload")

    if tool_payload:
        clean_answer = raw_answer.strip()
        json_data = tool_payload
    elif ws_handler:
        clean_answer, json_data = ws_handler.extract_fallback_payload(raw_answer)
    else:
        clean_answer = raw_answer
        json_data = {}

    # Absence vs. Retrieval Miss Distinction
    is_negative = is_negative_or_irrelevant_response(clean_answer)
    if is_negative:
        citations = []
        if not search_meta.get("is_full_scan", False) and "passages searched" not in clean_answer.lower() and search_meta.get("searched_passages_summary"):
            clean_answer += f"\n\n*(I couldn't find this in the passages searched: {search_meta.get('searched_passages_summary')})*"

    if not req.silent:
        await chat_repo.save_message(
            req.chat_id,
            "assistant",
            clean_answer,
            response["token_count"],
            citations_json=json.dumps(citations)
        )

    # Update persistent analysis metrics depending on workspace type (concurrency locked)
    existing_results = {}
    if isinstance(json_data, dict):
        chat_lock = await get_chat_lock(req.chat_id)
        async with chat_lock:
            try:
                # Re-fetch latest chat state under lock (metadata only, no heavy blobs)
                latest_chat = await chat_repo.get_chat(req.chat_id, include_heavy=False)
                existing_results_json = latest_chat.get("analysis_results_json") if latest_chat else None
                existing_results = json.loads(existing_results_json) if existing_results_json else {}

                if ws_handler:
                    existing_results = await ws_handler.post_process_chat(req.question, clean_answer, json_data, existing_results, req=req)
                    await chat_repo.update_chat_analysis_results(req.chat_id, json.dumps(existing_results))
            except Exception as update_err:
                logger.error(f"Failed to update chat analysis results: {update_err}")

    # Dynamically extract public metrics declared in the workspace's schema
    public_metrics = ws_handler.get_public_metrics(existing_results) if ws_handler else {}

    res_payload = {
        "answer": clean_answer,
        "sources": ["pdf"],
        "token_count": response["token_count"],
        "citations": citations,
        "suggestions": response.get("suggestions", []),
        "analysis": public_metrics
    }
    # Backward compatibility: safely project non-colliding fields to root
    RESERVED_KEYS = {"answer", "sources", "token_count", "citations", "suggestions", "analysis", "tool_payload"}
    for k, v in public_metrics.items():
        if k not in RESERVED_KEYS:
            res_payload[k] = v
    if "tool_payload" in response:
        res_payload["tool_payload"] = response["tool_payload"]

    return res_payload


class StreamingProseFilter:
    """
    Buffers and filters tokens in real time, preventing structured payloads
    (<json_payload>, etc.) from leaking into the user-facing chat bubble.
    """
    def __init__(self):
        self.buffer = ""
        self.suppressing = False
        self.full_content = []
        # Removed generic "```json" so user questions requesting JSON code blocks don't get cut off.
        # Only match explicit structured payload delimiters.
        self.TAG_TRIGGERS = [
            "<json_payload", "<json-payload", "<payload", "<json>",
            "### json payload", "### 1. json payload", "### 2. json payload"
        ]

    def process_chunk(self, chunk: str) -> str:
        self.full_content.append(chunk)
        if self.suppressing:
            return ""

        self.buffer += chunk
        lower_buf = self.buffer.lower()

        # Find earliest matching tag in the buffer so later tags don't shadow earlier ones
        matching_tags = [tag for tag in self.TAG_TRIGGERS if tag in lower_buf]
        if matching_tags:
            self.suppressing = True
            earliest_idx = min(lower_buf.find(tag) for tag in matching_tags)
            visible = self.buffer[:earliest_idx]
            self.buffer = ""
            return visible

        # Keep potential partial delimiter in sliding buffer, yield safe prefix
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
        return self.buffer

    def get_full_text(self) -> str:
        return "".join(self.full_content)


@router.post("/chat/stream")
async def pdf_chat_stream(
    req: Request_Format,
    chat: dict = Depends(get_authorized_chat),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    vector_service: PineconeVectorService = Depends(get_vector_service),
    llm_service: GroqLLMService = Depends(get_llm_service),
):
    async def sse_generator() -> AsyncGenerator[str, None]:
        if chat.get("status") == "processing":
            yield f"data: {json.dumps({'type': 'token', 'content': 'I am still reading and indexing your document. Please wait a moment.'})}\n\n"
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
            yield f"data: {json.dumps({'type': 'analysis', 'analysis': {}})}\n\n"
            yield "data: [DONE]\n\n"
            return
        elif chat.get("status") == "failed":
            yield f"data: {json.dumps({'type': 'token', 'content': 'Failed to extract text from the document. Please delete this chat and upload a valid PDF.'})}\n\n"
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

        # 1. Check workspace custom interactive commands (e.g. /review, /exam, /export)
        if ws_handler:
            existing_results_json = chat.get("analysis_results_json")
            existing_results = json.loads(existing_results_json) if existing_results_json else {}
            sig = inspect.signature(ws_handler.handle_custom_command)
            if "chat_data" in sig.parameters:
                custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req, chat_data=chat)
            else:
                custom_res = await ws_handler.handle_custom_command(req.question, req.chat_id, existing_results, req=req)

            if custom_res is not None:
                if not req.silent:
                    await chat_repo.save_message(req.chat_id, "user", req.question, None)
                    await chat_repo.save_message(
                        req.chat_id,
                        "assistant",
                        custom_res.get("answer", ""),
                        custom_res.get("token_count", 0),
                        citations_json=json.dumps(custom_res.get("citations", []))
                    )
                updated_res = existing_results
                if "_updated_results" in custom_res:
                    updated_res = custom_res.pop("_updated_results")
                    chat_lock = await get_chat_lock(req.chat_id)
                    async with chat_lock:
                        await chat_repo.update_chat_analysis_results(req.chat_id, json.dumps(updated_res))

                public_metrics = ws_handler.get_public_metrics(updated_res)
                if "analysis" not in custom_res:
                    custom_res["analysis"] = public_metrics

                # Yield custom answer, citations, and analysis
                yield f"data: {json.dumps({'type': 'citations', 'citations': custom_res.get('citations', [])})}\n\n"
                if custom_res.get("answer"):
                    yield f"data: {json.dumps({'type': 'token', 'content': custom_res.get('answer')})}\n\n"
                yield f"data: {json.dumps({'type': 'analysis', 'analysis': public_metrics})}\n\n"
                yield "data: [DONE]\n\n"
                return

        retrieval_cfg = ws_handler.retrieval_config if ws_handler else get_workspace_config(wt.value).retrieval

        if is_conversational_query(req.question):
            raw_context = ""
            context = ""
            citations = []
            search_meta = {"is_full_scan": False, "searched_pages": [], "searched_passages_summary": ""}
        else:
            raw_context, citations, search_meta = await _retrieval_service.retrieve_context(
                chat_id=req.chat_id,
                question=req.question,
                page=req.page,
                chunks_json=chat.get("chunks_json"),
                vector_service=vector_service,
                config=retrieval_cfg,
                raw_text=chat.get("raw_text")
            )
            context = ws_handler.format_untrusted_context(
                raw_context,
                searched_pages=search_meta.get("searched_pages", []),
                is_full_scan=search_meta.get("is_full_scan", False)
            ) if raw_context and ws_handler else raw_context

        # Emit initial citations event
        yield f"data: {json.dumps({'type': 'citations', 'citations': citations})}\n\n"

        if not req.silent:
            await chat_repo.save_message(req.chat_id, "user", req.question, None)

        history = await chat_repo.load_messages(req.chat_id)
        history_text = build_cleaned_history(history, max_items=10)

        state = {
            "chat_id": req.chat_id,
            "context": context,
            "raw_context": raw_context,
            "search_meta": search_meta,
            "question": req.question.strip(),
            "llm_service": llm_service,
            "chat_repo": chat_repo,
            "workspace_type": wt.value,
            "chat_data": chat
        }

        # Stream tokens with delimiter filtering to prevent half-baked JSON leaks
        prose_filter = StreamingProseFilter()
        try:
            async for chunk in ws_handler.stream_chat(state, history_text):
                safe_text = prose_filter.process_chunk(chunk)
                if safe_text:
                    yield f"data: {json.dumps({'type': 'token', 'content': safe_text})}\n\n"

            trailing = prose_filter.flush_remaining()
            if trailing:
                yield f"data: {json.dumps({'type': 'token', 'content': trailing})}\n\n"
        except asyncio.CancelledError:
            logger.warning(f"Client disconnected during streaming for chat_id={req.chat_id}")
            if not req.silent:
                saved_text = (prose_filter.get_full_text() or "").strip()
                if saved_text:
                    saved_text += " [stream disconnected]"
                    try:
                        await asyncio.shield(chat_repo.save_message(
                            req.chat_id,
                            "assistant",
                            saved_text,
                            len(saved_text.split()),
                            citations_json=json.dumps(citations),
                            status="disconnected"
                        ))
                    except Exception as shield_err:
                        logger.error(f"Failed to shield-save assistant message on disconnect: {shield_err}")
            raise
        except Exception as stream_err:
            logger.error(f"Stream generation error: {stream_err}", exc_info=True)
            err_msg = sanitize_error_message(stream_err)
            yield f"data: {json.dumps({'type': 'error', 'error': err_msg})}\n\n"
            if not req.silent:
                saved_text = (prose_filter.get_full_text() or "").strip()
                if saved_text:
                    saved_text += " [stream interrupted]"
                    await chat_repo.save_message(
                        req.chat_id,
                        "assistant",
                        saved_text,
                        len(saved_text.split()),
                        citations_json=json.dumps([]),
                        status="interrupted"
                    )
            yield "data: [DONE]\n\n"
            return

        full_raw = prose_filter.get_full_text()
        if ws_handler:
            clean_answer, json_data = ws_handler.extract_fallback_payload(full_raw)
        else:
            clean_answer = full_raw
            json_data = {}

        is_negative = is_negative_or_irrelevant_response(clean_answer)
        if is_negative:
            citations = []
            if not search_meta.get("is_full_scan", False) and "passages searched" not in clean_answer.lower() and search_meta.get("searched_passages_summary"):
                clean_answer += f"\n\n*(I couldn't find this in the passages searched: {search_meta.get('searched_passages_summary')})*"
            # Proactively emit empty citations update to remove any tentative badges
            yield f"data: {json.dumps({'type': 'citations', 'citations': []})}\n\n"
        else:
            yield f"data: {json.dumps({'type': 'citations', 'citations': citations})}\n\n"

        # Save assistant message to database with complete status if non-empty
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

        # Concurrency-safe analytics update
        existing_results = {}
        if isinstance(json_data, dict):
            chat_lock = await get_chat_lock(req.chat_id)
            async with chat_lock:
                try:
                    latest_chat = await chat_repo.get_chat(req.chat_id, include_heavy=False)
                    existing_results_json = latest_chat.get("analysis_results_json") if latest_chat else None
                    existing_results = json.loads(existing_results_json) if existing_results_json else {}

                    if ws_handler:
                        existing_results = await ws_handler.post_process_chat(req.question, clean_answer, json_data, existing_results, req=req)
                        await chat_repo.update_chat_analysis_results(req.chat_id, json.dumps(existing_results))
                except Exception as update_err:
                    logger.error(f"Failed to update chat analysis results during stream: {update_err}")

        public_metrics = ws_handler.get_public_metrics(existing_results) if ws_handler else {}

        # Emit atomic completed analysis event
        yield f"data: {json.dumps({'type': 'analysis', 'analysis': public_metrics})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse_generator(), media_type="text/event-stream")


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
    chats = await chat_repo.load_chats(workspace_type=target_ws, user_id=current_user["user_id"])
    return {"chats": chats}


@router.delete("/delete")
async def chat_delete(
    req: Request_Delete,
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo),
    vector_service: PineconeVectorService = Depends(get_vector_service),
    current_user: dict = Depends(get_current_user)
):
    try:
        await vector_service.delete_index(req.chat_id)
    except Exception as e:
        logger.error(f"Error purging Pinecone vectors for chat session {req.chat_id}: {e}")

    await chat_repo.delete_chat(req.chat_id, user_id=current_user["user_id"])
    await release_chat_lock(req.chat_id)
    raw_ws = chat.get("workspace_type")
    if raw_ws:
        try:
            ws_handler = get_workspace(raw_ws)
            if ws_handler:
                await ws_handler.on_delete(req.chat_id)
        except Exception as del_err:
            logger.warning(f"Error executing workspace on_delete hook for {req.chat_id}: {del_err}")
    return {"success": True}


@router.post("/chats/{chat_id}/clipboard")
async def save_clipboard_items(
    chat_id: str,
    payload: dict,
    chat: dict = Depends(get_authorized_chat_metadata),
    chat_repo: SQLAlchemyChatRepository = Depends(get_chat_repo)
):
    results_json = chat.get("analysis_results_json")
    results = json.loads(results_json) if results_json else {}
    results["pinned_responses"] = payload.get("items", [])

    chat_lock = await get_chat_lock(chat_id)
    async with chat_lock:
        await chat_repo.update_chat_analysis_results(chat_id, json.dumps(results))

    return {"success": True, "pinned_responses": results["pinned_responses"]}

