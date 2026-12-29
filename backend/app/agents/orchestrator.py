from typing import TypedDict, Optional
from backend.app.services.llm_service import GroqLLMService
from backend.app.repositories.chat_repository import SQLAlchemyChatRepository

from backend.app.workspaces.registry import get_workspace
from backend.app.services.history_service import build_cleaned_history

class State(TypedDict, total=False):
    chat_id: str
    context: str
    search_meta: Optional[dict]
    question: str
    answer: str
    token_count: int
    llm_service: GroqLLMService
    chat_repo: SQLAlchemyChatRepository
    workspace_type: Optional[str]
    chat_data: Optional[dict]
    tool_payload: Optional[dict]
    suggestions: Optional[list]
    prior_messages: list

async def chat_node(state: State):
    workspace_type = state["workspace_type"]
    history = state["prior_messages"]
    history_text = build_cleaned_history(history, max_items=10)

    ws_handler = get_workspace(workspace_type)
    res = await ws_handler.execute_chat(state, history_text)

    response_payload = {
        "answer": res["answer"],
        "token_count": res["token_count"]
    }
    if "suggestions" in res:
        response_payload["suggestions"] = res["suggestions"]
    if "tool_payload" in res:
        response_payload["tool_payload"] = res["tool_payload"]
    return response_payload
