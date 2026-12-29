import asyncio
import json
import logging
import re
from bisect import bisect_left
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from backend.app.services.ai_usage import AIQuotaExceeded, create_completion
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import get_workspace_config
from backend.app.workspaces.spreadsheet_analytics.engine import analyze_spreadsheet_data
from backend.app.workspaces.spreadsheet_analytics.prompts import SHEET_PROMPT
from backend.app.workspaces.spreadsheet_analytics.schemas import SpreadsheetAnalyticsSchema
from backend.app.workspaces.spreadsheet_analytics.sheet_reply import QUERY_TOOL, Reply, write_reply
from backend.app.workspaces.spreadsheet_analytics.sheet_sql import Sheets
from backend.app.workspaces.spreadsheet_analytics.sheet_trends import TRENDS_TOOL, write_trends

logger = logging.getLogger(__name__)

MAX_CACHED_CELLS = 2_000_000
MAX_CACHED_SHEETS = 10
_in_memory_table_cache: OrderedDict[str, List[Dict[str, Any]]] = OrderedDict()
_loaded_sheets: OrderedDict[str, Sheets] = OrderedDict()

def clear_table_cache(chat_id: str) -> None:
    _in_memory_table_cache.pop(chat_id, None)
    sheets = _loaded_sheets.pop(chat_id, None)
    if sheets:
        sheets.close()

def _store_in_cache(chat_id: str, rows: List[Dict[str, Any]]) -> None:
    if not chat_id:
        return
    _in_memory_table_cache[chat_id] = rows
    _in_memory_table_cache.move_to_end(chat_id)
    cells = sum(sum(map(len, kept)) for kept in _in_memory_table_cache.values())
    while cells > MAX_CACHED_CELLS and len(_in_memory_table_cache) > 1:
        _, oldest = _in_memory_table_cache.popitem(last=False)
        cells -= sum(map(len, oldest))

def keep_sheets(chat_id: str, sheets: Sheets) -> None:
    unused = [_loaded_sheets.pop(chat_id, None)]
    if chat_id:
        _loaded_sheets[chat_id] = sheets
    else:
        unused.append(sheets)
    if len(_loaded_sheets) > MAX_CACHED_SHEETS:
        unused.append(_loaded_sheets.popitem(last=False)[1])
    for old in filter(None, unused):
        old.close()

async def get_cached_rows(chat_id: str, chat_data: dict) -> List[dict]:
    if chat_id and chat_id in _in_memory_table_cache:
        _in_memory_table_cache.move_to_end(chat_id)
        return _in_memory_table_cache[chat_id]

    table_json = chat_data.get("table_data_json") if chat_data else None
    if table_json:
        try:
            rows = json.loads(table_json)
            if isinstance(rows, list) and len(rows) > 0:
                _store_in_cache(chat_id, rows)
                return rows
        except Exception as e:
            logger.warning("Failed to load spreadsheet data for chat %s (%s)", chat_id, type(e).__name__)

    return []

NOT_CALCULATED = "Written by AI from your sheet. Nothing here was calculated."

def label_uncalculated(answer: str) -> str:
    answer = re.split(r'<(?:json_payload|json-payload|payload|json)\b|###\s*\d*\.?\s*JSON\s*PAYLOAD', answer, maxsplit=1, flags=re.IGNORECASE)[0]
    answer = answer.replace(NOT_CALCULATED, '').strip()
    if not answer:
        raise RuntimeError("Docent couldn't answer that. Try asking in another way.")
    return f"{answer}\n\n{NOT_CALCULATED}"

ROWS_PER_PAGE = 100

def sheet_page(rows: List[dict], row_meta: dict, table_index: int, offset: int, row: Optional[int]) -> Optional[Dict[str, Any]]:
    tables = row_meta.get('tables') or []
    if table_index >= len(tables):
        return None
    table = tables[table_index]
    sheet_rows = rows[table['start']:table['end']]
    if not sheet_rows:
        return None
    if row is not None:
        offset = min(bisect_left(sheet_rows, row, key=lambda item: item['_row_num']), len(sheet_rows) - 1)
    offset -= offset % ROWS_PER_PAGE
    columns = [name for name in sheet_rows[0] if name != '_row_num']

    def cell(value):
        text = '' if value is None else str(value)
        return text if len(text) <= 200 else text[:200] + '…'

    return {
        'filename': table['filename'], 'sheet': table.get('sheet'), 'columns': columns,
        'rows': [{'number': item['_row_num'], 'cells': [cell(item.get(name)) for name in columns]} for item in sheet_rows[offset:offset + ROWS_PER_PAGE]],
        'offset': offset, 'page_size': ROWS_PER_PAGE, 'total': len(sheet_rows),
    }

def check_tables(rows: List[dict], row_meta: dict) -> Optional[str]:
    tables = row_meta.get('tables')
    if not rows:
        return 'No spreadsheet table is available. Please upload a spreadsheet with data.'
    if not isinstance(tables, list):
        return 'Spreadsheet table information is incomplete. Please upload the file again.'
    previous_end = 0
    for table in tables:
        if (not isinstance(table, dict) or type(table.get('start')) is not int or type(table.get('end')) is not int
                or table['start'] != previous_end or table['end'] <= table['start'] or table['end'] > len(rows)
                or not isinstance(table.get('filename'), str) or not isinstance(table.get('file_index'), int)
                or (table.get('sheet') is not None and not isinstance(table.get('sheet'), str))):
            return 'Spreadsheet table information is incomplete. Please upload the file again.'
        previous_end = table['end']
    if previous_end != len(rows):
        return 'Spreadsheet table information is incomplete. Please upload the file again.'
    return None

def answer_calls(sheets: Sheets, question: str, calls: List[Tuple[str, Any]], known: List[str], done: List[str]) -> Reply:
    answer = Reply([])
    for name, arguments in calls:
        try:
            args = json.loads(arguments)
        except (TypeError, ValueError):
            args = None
        if not isinstance(args, dict):
            answer = answer.add(Reply([], errors=["the request wasn't a valid JSON object"], unanswered=1))
            continue
        named = args.get('missing') if isinstance(args.get('missing'), list) else [args.get('missing')]
        args = {**args, 'missing': [item for item in named if isinstance(item, str) and item.strip() and item.casefold() not in known]}
        known += [item.casefold() for item in args['missing']]
        finished = done + answer.done
        answer = answer.add(write_trends(sheets, args, finished) if name == 'find_trends' else write_reply(sheets, args, question, finished))
    return answer

class SpreadsheetAnalyticsWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.SPREADSHEET_ANALYTICS
    schema_class = SpreadsheetAnalyticsSchema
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
            tables = (row_meta or {}).get('tables') or []
            if table_data and len(tables) > 1:
                table_data = table_data[tables[0]['start']:tables[0]['end']]
            if table_data is not None and len(table_data) > 0:
                sheet_metrics = analyze_spreadsheet_data(structured_rows=table_data)
            else:
                sheet_metrics = analyze_spreadsheet_data(raw_text=full_text)

            return {
                "variables": sheet_metrics["variables"],
                "outliers": sheet_metrics["outliers"],
                "total_outliers": sheet_metrics.get("total_outliers", len(sheet_metrics["outliers"])),
                "target_metric": sheet_metrics.get("target_metric", ""),
                "baseline_total": sheet_metrics.get("baseline_total", 0.0),
                "summary_stats": sheet_metrics.get("summary_stats", {}),
                "trend": sheet_metrics.get("trend", []),
                "trend_type": sheet_metrics.get("trend_type", "row_order"),
                "trend_label": sheet_metrics.get("trend_label", "Row Order (Sequential)"),
                "row_meta": row_meta or {"total_rows": len(table_data) if table_data else 0, "ingested_rows": len(table_data) if table_data else 0, "is_capped": False}
            }
        except Exception as e:
            logger.error("Spreadsheet upload analysis failed (%s)", type(e).__name__)
            return {
                "variables": [],
                "outliers": [],
                "target_metric": "",
                "baseline_total": 0.0,
                "summary_stats": {},
                "trend": [],
                "row_meta": row_meta or {}
            }

    async def on_delete(self, chat_id: str) -> None:
        clear_table_cache(chat_id)

    async def _ask(self, llm: Any, messages: List[Dict[str, Any]]) -> Any:
        for last_try in (False, True):
            try:
                return await create_completion(
                    llm.groq_client, "spreadsheet_planning", model=llm.model_name, messages=messages,
                    temperature=0.1, max_tokens=2048, tools=[QUERY_TOOL, TRENDS_TOOL], tool_choice="auto")
            except AIQuotaExceeded:
                raise
            except Exception as error:
                logger.warning("Groq spreadsheet request failed (%s)", type(error).__name__)
                status = getattr(error, "status_code", None)
                unreadable = status == 400
                if status == 413 or not unreadable and status != 429 and "rate limit" not in str(error).lower() or last_try and not unreadable:
                    raise
                if not unreadable:
                    await asyncio.sleep(2.5)
        return None

    async def _answer(self, state: Dict[str, Any], history_text: str) -> Tuple[Reply, int]:
        chat_id, chat_repo = state.get("chat_id"), state.get("chat_repo")
        chat_data = state.get("chat_data") or (await chat_repo.get_chat(chat_id) if chat_repo and chat_id else {})
        try:
            row_meta = json.loads(chat_data.get("analysis_results_json") or '{}').get("row_meta") or {}
        except (TypeError, ValueError, AttributeError):
            row_meta = {}
        sheets = _loaded_sheets.pop(chat_id, None)
        if not sheets:
            rows = await get_cached_rows(chat_id, chat_data)
            problem = check_tables(rows, row_meta)
            if problem:
                return Reply([problem]), 0
            sheets = await asyncio.to_thread(Sheets, rows, row_meta["tables"])
        answer = await self._ask_and_run(state, history_text, sheets, row_meta)
        keep_sheets(chat_id, sheets)
        return answer

    async def _ask_and_run(self, state: Dict[str, Any], history_text: str, sheets: Sheets, row_meta: Dict[str, Any]) -> Tuple[Reply, int]:
        left_out = ''
        if row_meta.get("is_capped"):
            left_out = (f"This uses {row_meta['ingested_rows']:,} of the file's {row_meta['total_rows']:,} rows, so some rows or sheets may be missing.")
        described = self.format_untrusted_context(f"{sheets.describe()}\n{left_out}")
        history = f"Earlier messages:\n{self.format_untrusted_context(history_text)}\n\n" if history_text.strip() else ''
        messages = [{"role": "system", "content": f"{SHEET_PROMPT}\n\n{described}"}, {"role": "user", "content": f"{history}Question: {state['question']}"}]

        answer, known, tokens = Reply([]), [], 0
        for first_try in (True, False):
            try:
                response = await self._ask(state["llm_service"], messages)
            except Exception:
                if not answer.done:
                    raise
                answer.parts.append("The AI stopped responding, so this may not be the full answer.")
                break
            if response is None:
                answer.unanswered = answer.unanswered or 1
                break
            tokens += getattr(getattr(response, "usage", None), "total_tokens", None) or 0
            message = response.choices[0].message
            if not message.tool_calls:
                if answer.unanswered:
                    break
                if first_try and not (message.content or '').strip():
                    continue
                return Reply([label_uncalculated(message.content or '')]), tokens
            calls = [(call.function.name, call.function.arguments) for call in message.tool_calls]
            named = len(known)
            reply = await asyncio.to_thread(answer_calls, sheets, state["question"], calls, known, answer.done)
            if answer.unanswered:
                still_open = answer.unanswered - await asyncio.to_thread(sheets.count_new, reply.done, answer.done) - (len(known) - named)
                reply.unanswered = max(still_open, min(1, len(reply.errors)), 0)
                answer.unanswered = 0
            answer = answer.add(reply)
            if not reply.errors:
                break
            failed = self.format_untrusted_context('\n\n'.join(reply.errors))
            messages.append({"role": "user", "content": f"These parts of your request failed. Send only these again, corrected. The rest worked.\n{failed}"})
        if left_out and answer.done:
            answer.parts.append(f"*(Note: {left_out})*")
        return answer, tokens

    async def stream_chat(self, state: Dict[str, Any], history_text: str):
        reply, _ = await self._answer(state, history_text)
        state["row_sources"] = reply.sources
        yield reply.text

    async def execute_chat(self, state: Dict[str, Any], history_text: str) -> Dict[str, Any]:
        reply, tokens = await self._answer(state, history_text)
        state["row_sources"] = reply.sources
        return {"answer": reply.text, "token_count": tokens}
