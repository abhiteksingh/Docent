import json
import logging
import re
from datetime import date, timedelta
from typing import List, Dict, Any, Optional
from groq import AsyncGroq

from backend.app.services.ai_usage import AIQuotaExceeded, create_completion
from backend.app.services.numbered_lines import chosen_lines, number_lines, shown_lines, split_lines
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.config.settings import settings
from backend.app.workspaces.spaced_learning.prompts import (
    STUDY_CHAT_PROMPT,
    INITIAL_STUDY_GUIDE_PROMPT
)
from backend.app.workspaces.spaced_learning.schedule import GRADES, parse_date, rate_card, set_due

from backend.app.workspaces.spaced_learning.schemas import SpacedLearningSchema

logger = logging.getLogger(__name__)

STUDY_CHARS = 12_000
PASSAGE_CHARS = 1000

def pick_study_lines(lines: List[dict]) -> List[int]:
    files = {}
    for position, line in enumerate(lines):
        files.setdefault(line["filename"], []).append(position)
    length = [len(f"{number}: {line['text']}\n") for number, line in enumerate(lines, 1)]
    sizes = {name: sum(length[position] for position in positions) for name, positions in files.items()}

    picked = set()
    room = STUDY_CHARS
    for done, name in enumerate(sorted(files, key=sizes.get)):
        share = room // (len(files) - done)
        chosen = set(files[name])
        if sizes[name] > share:
            count = share // PASSAGE_CHARS
            section = sizes[name] / count
            chosen, before, used = set(), 0, [0] * count
            for position in files[name]:
                index = min(int(before // section), count - 1)
                if before >= index * section + (section - PASSAGE_CHARS) / 2 and (not used[index] or used[index] + length[position] <= PASSAGE_CHARS):
                    chosen.add(position)
                    used[index] += length[position]
                before += length[position]
        picked |= chosen
        room -= sum(length[position] for position in chosen)
    return sorted(picked)

def cards_with_source(cards: Any, lines: List[dict], picked: List[int], filename: str) -> List[dict]:
    kept = []
    for card in cards if isinstance(cards, list) else []:
        if not isinstance(card, dict) or not all(
            isinstance(card.get(key), str) and card[key].strip() for key in ("topic", "question", "answer")
        ):
            continue
        source = chosen_lines(card.get("lines"), picked)
        if not source:
            continue
        kept.append({
            "id": 101 + len(kept),
            "topic": card["topic"],
            "question": card["question"],
            "answer": card["answer"],
            "sources": [{**line, "filename": line["filename"] or filename} for line in shown_lines(source, lines)],
            "grade": "New",
        })
    return kept

def _command_reply(answer: str) -> Dict[str, Any]:
    return {"answer": answer, "sources": [], "token_count": 0, "citations": []}

class SpacedLearningWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.SPACED_LEARNING
    schema_class = SpacedLearningSchema
    _cfg = get_workspace_config(workspace_type)
    retrieval_config = _cfg.retrieval
    chat_prompt = STUDY_CHAT_PROMPT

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
            picked = pick_study_lines(lines)
            groq_client = AsyncGroq(api_key=settings.groq_api_key, max_retries=0)
            formatted_prompt = INITIAL_STUDY_GUIDE_PROMPT.format(
                study_text=self.sanitize_untrusted_text(number_lines(lines, picked))
            )
            raw_res = await create_completion(groq_client, "upload_study_guide",
                model=settings.llm_model,
                messages=[{"role": "user", "content": formatted_prompt}],
                temperature=0.2,
                response_format={"type": "json_object"}
            )
            reply = json.loads(raw_res.choices[0].message.content.strip())
            if "flashcards" not in reply:
                raise ValueError("The reply had no flashcards")
            analysis_results = {"flashcards": cards_with_source(reply["flashcards"], lines, picked, pages_data[0].get("filename", ""))}
            analysis_results["cards_from_part"] = len(picked) < len(lines)
            if not analysis_results["flashcards"]:
                analysis_results["upload_warnings"] = ["No flashcards could be matched to this document, so none are shown. You can still ask questions about it."]
            return analysis_results
        except Exception as e:
            logger.error("Spaced Learning upload analysis failed (%s)", type(e).__name__)
            result = {"flashcards": []}
            if not isinstance(e, AIQuotaExceeded):
                result["upload_warnings"] = ["Flashcards couldn't be made this time. Upload the file again to retry, or ask questions about it."]
            return result

    async def handle_custom_command(
        self,
        question: str,
        chat_id: str,
        existing_results: dict,
        req: Any = None,
        chat_data: dict = None
    ) -> Optional[Dict[str, Any]]:
        clean_q = question.strip()
        lower_q = clean_q.lower()

        if not clean_q.startswith("/"):
            return None

        if lower_q.split()[0] in ("/set_exam_date", "/exam"):
            date_val = None
            if lower_q != "/set_exam_date":
                date_val = parse_date(re.sub(r"^/(?:set_exam_date|exam)\s*", "", clean_q, flags=re.IGNORECASE))
                if not date_val:
                    return _command_reply("That isn't a valid date, so nothing was changed. Use year-month-day, such as /exam 2027-03-15.")
                if date.fromisoformat(date_val) < date.today() - timedelta(days=1):
                    return _command_reply("That exam date has passed.")
                existing_results["exam_date"] = date_val
            else:
                existing_results.pop("exam_date", None)

            flashcards = existing_results.get("flashcards", [])
            for card in flashcards:
                set_due(card, date_val)

            return {
                **_command_reply(f"Your exam date is now {date_val}." if date_val else "Exam date removed."),
                "flashcards": flashcards,
                "_updated_results": existing_results
            }

        if lower_q.split()[0] == "/review":
            try:
                cmd_data = json.loads(clean_q[len("/review"):])
                grade = cmd_data.get("grade")
                today = parse_date(cmd_data["today"])

                flashcards = existing_results.get("flashcards", [])
                if grade not in GRADES or not any(card.get("id") == cmd_data.get("id") for card in flashcards):
                    raise ValueError("Unknown card or grade")
                if abs(date.fromisoformat(today) - date.today()) > timedelta(days=1):
                    raise ValueError("Wrong date")

                rate_card(flashcards, cmd_data["id"], grade, today, existing_results.get("exam_date"))
                return {
                    **_command_reply(""),
                    "flashcards": flashcards,
                    "_updated_results": existing_results
                }
            except Exception as e:
                logger.error("Error handling /review for chat %s (%s)", chat_id, type(e).__name__)
                return _command_reply("That review couldn't be saved. Use the Again, Hard, Good or Easy buttons on a card.")

        return None

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        return self.format_chat_message(state, history_text), 0.5, 2048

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
            "token_count": tokens
        }
        if parsed_data:
            res["tool_payload"] = parsed_data
        return res
