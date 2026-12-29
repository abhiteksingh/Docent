import logging
import json
import re
from typing import Any, Collection, Dict, List, Optional
from groq import AsyncGroq

from backend.app.services.ai_usage import AIQuotaExceeded, create_completion
from backend.app.services.numbered_lines import LEFT_OUT, chosen_lines, first_lines, joined_lines, number_lines, split_lines
from backend.app.config.settings import settings
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.interview_simulator.prompts import (
    INITIAL_CV_AUDIT_PROMPT, INTERVIEW_CHAT_PROMPT, JOB_MATCH_PROMPT, ONLY_THEIR_FACTS, PRACTICE_PREFIX, PRACTICE_PROMPT, PRACTICE_SHAPE
)
from backend.app.workspaces.interview_simulator.ats import CV_SECTIONS, check_ats_structure
from backend.app.workspaces.interview_simulator.schemas import InterviewSimulatorSchema

logger = logging.getLogger(__name__)

_MAX_CHAT_CONTEXT_CHARS = 32000
_MAX_INITIAL_REVIEW_CHARS = 10000
_MAX_REQUIREMENTS = 8


def _cv_line(numbers: Any, lines: List[dict], picked: Collection[int]) -> str:
    parts = joined_lines(chosen_lines(numbers, picked), lines)
    texts = (" ".join(lines[position]["text"] for position in part) for part in parts)
    return f" {LEFT_OUT} ".join(re.sub(r"^[-\u2013*\u2022\u00b7\u25aa\u25cf\u25e6]\s+(?!\d)", "", text) for text in texts)


def items_with_cv_line(items: Any, shown_as: str, fields: tuple, lines: List[dict], picked: List[int]) -> List[dict]:
    return [
        {shown_as: line, **{field: item[field].strip() for field in fields}}
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict)
        and all(isinstance(item.get(field), str) and item[field].strip() for field in fields)
        and (line := _cv_line(item.get("lines"), lines, picked))
    ]


def job_match_rows(items: Any, lines: List[dict], picked: List[int], advert_lines: int) -> List[dict]:
    in_cv = {position for position in picked if position >= advert_lines}
    rows = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        requirement, match, question, practice = (
            item[key].strip() if isinstance(item.get(key), str) else "" for key in ("requirement", "match", "question", "practice")
        )
        if not requirement or match not in ("yes", "partly", "no") or not chosen_lines(item.get("asked"), range(advert_lines)):
            continue
        line = "" if match == "no" else _cv_line(item.get("lines"), lines, in_cv)
        if match != "no" and not line:
            match, practice = "unconfirmed", ""
        rows.append({
            "requirement": requirement, "match": match, "line": line,
            "question": "" if match == "yes" else question, "practice": practice
        })
    return rows[:_MAX_REQUIREMENTS]


class InterviewSimulatorWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.INTERVIEW_SIMULATOR
    schema_class = InterviewSimulatorSchema
    chat_prompt = INTERVIEW_CHAT_PROMPT
    _cfg = get_workspace_config(WorkspaceType.INTERVIEW_SIMULATOR)
    retrieval_config = _cfg.retrieval

    @staticmethod
    def citation_context_complete(context: str) -> bool:
        return len(context) <= _MAX_CHAT_CONTEXT_CHARS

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
            ats_checklist = check_ats_structure(full_text)
        except Exception as e:
            logger.error("Interview Simulator ATS scan failed (%s)", type(e).__name__)
            ats_checklist = {
                "missing_sections": ["Contact Information"],
                "missing_contact": True,
                "non_linear_warning": False,
                "encoding_warning": False,
            }

        empty_cv_analysis = {
            "strengths": [],
            "vague_claims": []
        }
        context_truncated = bool(full_text and len(full_text) > _MAX_CHAT_CONTEXT_CHARS)
        initial_review_truncated = bool(full_text and len(full_text) > _MAX_INITIAL_REVIEW_CHARS)

        if not full_text or len(full_text.strip()) < 150:
            return {
                "audit_status": "cannot_analyze",
                "context_truncated": context_truncated,
                "initial_review_truncated": initial_review_truncated,
                "ats_checklist": ats_checklist,
                "cv_analysis": empty_cv_analysis,
                "star_targets": []
            }

        try:
            lines = split_lines([{"text": full_text}])
            picked = first_lines(lines, _MAX_INITIAL_REVIEW_CHARS)
            cv_snippet = self.sanitize_untrusted_text(number_lines(lines, picked))
            groq_client = AsyncGroq(api_key=settings.groq_api_key, max_retries=0)
            formatted_prompt = INITIAL_CV_AUDIT_PROMPT.format(cv_text=cv_snippet)

            parsed_audit = None
            for attempt in range(2):
                try:
                    raw_res = await create_completion(groq_client, "upload_review",
                        model=settings.llm_model,
                        messages=[{"role": "user", "content": formatted_prompt}],
                        temperature=0.2,
                        response_format={"type": "json_object"}
                    )
                    res_content = raw_res.choices[0].message.content.strip()
                    parsed_audit = json.loads(res_content)
                    break
                except Exception as attempt_err:
                    logger.warning("Initial CV audit attempt %s failed (%s)", attempt + 1, type(attempt_err).__name__)

            if parsed_audit and isinstance(parsed_audit, dict):
                if parsed_audit.get("is_cv") is False:
                    logger.info("The uploaded file is not a CV")
                    return {
                        "audit_status": "cannot_analyze",
                        "context_truncated": context_truncated,
                        "initial_review_truncated": initial_review_truncated,
                        "ats_checklist": ats_checklist,
                        "cv_analysis": empty_cv_analysis,
                        "star_targets": []
                    }

                missing = parsed_audit.get("missing_sections")
                ats_checklist["missing_sections"] += [name for name in CV_SECTIONS if isinstance(missing, list) and name in missing]
                cv_analysis = parsed_audit.get("cv_analysis")
                if not isinstance(cv_analysis, dict):
                    cv_analysis = {}
                questions = items_with_cv_line(
                    parsed_audit.get("star_targets"), "topic", ("target_situation", "coaching_tip"), lines, picked
                )

                logger.info("Interview Simulator upload analysis completed")
                return {
                    "audit_status": "ok",
                    "context_truncated": context_truncated,
                    "initial_review_truncated": initial_review_truncated,
                    "ats_checklist": ats_checklist,
                    "cv_analysis": {
                        "strengths": items_with_cv_line(cv_analysis.get("strengths"), "line", ("reason",), lines, picked),
                        "vague_claims": items_with_cv_line(cv_analysis.get("vague_claims"), "line", ("fix",), lines, picked),
                    },
                    "star_targets": [{"id": number, **question} for number, question in enumerate(questions, 1)]
                }

            return {
                "audit_status": "failed",
                "context_truncated": context_truncated,
                "initial_review_truncated": initial_review_truncated,
                "ats_checklist": ats_checklist,
                "cv_analysis": empty_cv_analysis,
                "star_targets": []
            }

        except Exception as outer_err:
            logger.error("Interview Simulator upload analysis failed (%s)", type(outer_err).__name__)
            return {
                "audit_status": "failed",
                "context_truncated": context_truncated,
                "initial_review_truncated": initial_review_truncated,
                "ats_checklist": ats_checklist,
                "cv_analysis": empty_cv_analysis,
                "star_targets": []
            }

    async def handle_custom_command(
        self,
        question: str,
        chat_id: str,
        existing_results: dict,
        req: Any = None,
        chat_data: dict = None
    ) -> Optional[Dict[str, Any]]:
        command, _, advert = question.strip().partition(" ")
        if command != "/job_match":
            return None

        chunks = json.loads((chat_data or {}).get("chunks_json") or "[]")
        advert_lines = split_lines([{"text": advert}])
        cv_lines = split_lines([{"text": chunk.get("parent") or chunk.get("child") or ""} for chunk in chunks])
        lines = advert_lines + cv_lines
        picked = [len(advert_lines) + position for position in first_lines(cv_lines, _MAX_INITIAL_REVIEW_CHARS)]
        shown_advert, shown_cv = (self.sanitize_untrusted_text(number_lines(lines, part)) for part in (list(range(len(advert_lines))), picked))
        reply = {"answer": "", "sources": [], "token_count": 0, "citations": []}
        try:
            response = await create_completion(AsyncGroq(api_key=settings.groq_api_key, max_retries=0), "job_match",
                model=settings.llm_model,
                messages=[{"role": "user", "content": JOB_MATCH_PROMPT.format(
                    advert=shown_advert, cv=shown_cv
                )}],
                temperature=0.2,
                response_format={"type": "json_object"}
            )
            result = json.loads(response.choices[0].message.content)
            if result.get("is_advert") is False:
                return {**reply, "answer": "That doesn't look like a job advert. Paste the part that lists what they want."}
            rows = job_match_rows(result.get("requirements"), lines, picked, len(advert_lines))
            if not rows:
                raise ValueError("The reply had no requirements")
        except AIQuotaExceeded:
            raise
        except Exception as e:
            if getattr(e, "status_code", None) == 429:
                raise
            logger.error("Job match failed for chat %s (%s)", chat_id, type(e).__name__)
            return {**reply, "answer": "Couldn't compare them this time. Please try again."}

        existing_results["job_match"] = rows
        return {**reply, "job_match": rows, "_updated_results": existing_results}

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        if state["question"].startswith(PRACTICE_PREFIX):
            return f"{state['question']}\n\n{PRACTICE_SHAPE}", 0.3, 2048
        raw_ctx = state.get("context") or ""
        trunc_marker = "\n[... CV truncated for length ...]"
        is_wrapped = raw_ctx.startswith("<document_context ") and raw_ctx.endswith("</document_context>")
        if raw_ctx and not is_wrapped:
            raw_ctx = self.sanitize_untrusted_text(raw_ctx)

        if len(raw_ctx) > _MAX_CHAT_CONTEXT_CHARS:
            if is_wrapped:
                open_end = raw_ctx.find(">")
                open_tag = raw_ctx[:open_end + 1]
                close_tag = "\n</document_context>" if raw_ctx.endswith("\n</document_context>") else "</document_context>"
                inner = raw_ctx[open_end + 1 : len(raw_ctx) - len(close_tag)]
                max_inner = max(0, _MAX_CHAT_CONTEXT_CHARS - len(open_tag) - len(trunc_marker) - len(close_tag))
                raw_ctx = f"{open_tag}{inner[:max_inner]}{trunc_marker}{close_tag}"
            else:
                raw_ctx = raw_ctx[:_MAX_CHAT_CONTEXT_CHARS] + trunc_marker

        message = self.format_chat_message({**state, "context": raw_ctx}, history_text)
        return f"{message}\n\n{ONLY_THEIR_FACTS}", 0.3, 2048

    def chat_messages(self, message: str) -> List[Dict[str, str]]:
        if message.startswith(PRACTICE_PREFIX):
            return [{"role": "system", "content": PRACTICE_PROMPT}, {"role": "user", "content": message}]
        return super().chat_messages(message)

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

        return {
            "answer": raw_answer.strip(),
            "token_count": tokens
        }
