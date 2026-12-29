from typing import List, Dict, Any, Optional

from backend.app.services.ai_usage import create_completion
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.general_chat.prompts import GENERAL_CHAT_PROMPT

class GeneralChatWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.GENERAL_WORKSPACE
    _cfg = get_workspace_config(workspace_type)
    retrieval_config = _cfg.retrieval
    chat_prompt = GENERAL_CHAT_PROMPT

    async def on_upload(
        self,
        pages_data: List[dict],
        full_text: str,
        chunks: List[dict],
        chat_title: str,
        table_data: Optional[List[dict]] = None,
        row_meta: Optional[Dict[str, Any]] = None,
        **kwargs: Any
    ) -> Dict[str, Any]:
        return {}

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        return self.format_chat_message(state, history_text), 0.4, 2048

    async def execute_chat(
        self,
        state: Dict[str, Any],
        history_text: str
    ) -> Dict[str, Any]:
        llm = state["llm_service"]
        message, temperature, max_tokens = self.build_chat_prompt(state, history_text)

        raw_response = await create_completion(llm.groq_client, "chat",
            model=llm.model_name,
            messages=self.chat_messages(message),
            temperature=temperature,
            max_tokens=max_tokens,
        )

        answer = raw_response.choices[0].message.content.strip()
        tokens = raw_response.usage.total_tokens

        return {
            "answer": answer,
            "token_count": tokens
        }
