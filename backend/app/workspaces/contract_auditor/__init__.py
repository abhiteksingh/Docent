import json
import logging
from typing import List, Dict, Any, Optional
from fastapi.concurrency import run_in_threadpool
from groq import AsyncGroq

from backend.app.services.ai_usage import create_completion
from backend.app.services.numbered_lines import chosen_lines, number_lines, shown_lines, split_lines
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.config.settings import settings
from backend.app.workspaces.contract_auditor.prompts import (
    CONTRACT_REVIEW_PROMPT,
    CONTRACT_CHAT_PROMPT,
    SEVERAL_FILES
)
from backend.app.workspaces.contract_auditor.scanner import pick_lines

from backend.app.workspaces.contract_auditor.schemas import ContractAuditSchema

logger = logging.getLogger(__name__)

def _entries(items: Any, *fields: str) -> List[dict]:
    return [
        item for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and all(isinstance(item.get(field), str) and item[field].strip() for field in fields)
    ]

class ContractAuditorWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.CONTRACT_AUDITOR
    schema_class = ContractAuditSchema
    chat_prompt = CONTRACT_CHAT_PROMPT
    _cfg = get_workspace_config(workspace_type)
    retrieval_config = _cfg.retrieval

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
        try:
            lines = split_lines(pages_data)
            vector_service = kwargs.get("vector_service")
            picked = await run_in_threadpool(pick_lines, lines, vector_service and vector_service.embeddings.embed_documents)
            groq_client = AsyncGroq(api_key=settings.groq_api_key, max_retries=0)
            prompt = CONTRACT_REVIEW_PROMPT.format(contract=self.sanitize_untrusted_text(number_lines(lines, picked)))
            if lines and lines[0]["filename"]:
                prompt += f"\n\n{SEVERAL_FILES}"

            raw_res = await create_completion(groq_client, "upload_review",
                model=settings.llm_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                reasoning_effort="low",
                response_format={"type": "json_object"}
            )
            review = json.loads(raw_res.choices[0].message.content)
            truncated = len(picked) < len(lines)

            checks = []
            clashes = [pair for pair in _entries(review.get("pairs"), "title") if pair.get("relation") == "CONTRADICTION"]
            for pair in clashes:
                shown = shown_lines(chosen_lines(pair.get("lines"), picked), lines)
                if shown:
                    checks.append({"kind": "contradiction", "title": pair["title"].strip(), "why": "", "wording": "", "lines": shown})
            for risk in _entries(review.get("risks"), "title", "why"):
                shown = shown_lines(chosen_lines(risk.get("lines"), picked), lines)
                if shown:
                    wording = risk.get("wording")
                    checks.append({
                        "kind": "risk", "title": risk["title"].strip(), "why": risk["why"].strip(),
                        "wording": wording.strip() if isinstance(wording, str) else "", "lines": shown,
                    })
            dates = []
            for item in _entries(review.get("dates"), "when", "what"):
                shown = shown_lines(chosen_lines(item.get("lines"), picked), lines)
                if shown:
                    dates.append({"when": item["when"].strip(), "what": item["what"].strip(), "lines": shown})
            if not checks and not dates and (clashes or review.get("risks") != [] or review.get("dates") != []):
                raise ValueError("Nothing in the AI's review can be used")
            return {"checks": checks, "dates": dates, "audit_status": "ok", "review_truncated": truncated}

        except Exception as e:
            logger.warning("Contract review failed (%s)", type(e).__name__)
            return {"checks": [], "dates": [], "audit_status": "failed"}

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        return self.format_chat_message(state, history_text), 0.0, 2048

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

        choice = raw_response.choices[0]
        msg = choice.message
        raw_answer = getattr(msg, "content", "") or ""
        tokens = raw_response.usage.total_tokens if hasattr(raw_response, "usage") and raw_response.usage else 100

        clean_answer, parsed_data = self.extract_fallback_payload(raw_answer)

        res = {
            "answer": clean_answer,
            "token_count": tokens,
            "suggestions": [
                "Draft redline for this clause",
                "What is the market standard benchmark?",
                "What are the notice requirements?"
            ]
        }
        if parsed_data:
            res["tool_payload"] = parsed_data
        return res
