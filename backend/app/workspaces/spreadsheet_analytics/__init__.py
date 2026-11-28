import json
import time
import asyncio
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from langchain_core.prompts import PromptTemplate

from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import IngestionConfig, RetrievalConfig
from backend.app.workspaces.spreadsheet_analytics.prompts import SANDBOX_PROMPT
from backend.app.workspaces.spreadsheet_analytics.engine import (
    analyze_spreadsheet_data,
    compute_sensitivity_analysis,
    run_monte_carlo,
    solve_goal_seek,
    evaluate_query
)

from backend.app.workspaces.spreadsheet_analytics.schemas import SpreadsheetAnalyticsSchema

logger = logging.getLogger(__name__)

from collections import OrderedDict

# Condition 4: Bounded in-memory structured rows cache (LRU eviction, max 10 active sessions)
MAX_CACHE_SESSIONS = 10
_in_memory_table_cache: OrderedDict[str, List[Dict[str, Any]]] = OrderedDict()

def clear_table_cache(chat_id: str) -> None:
    _in_memory_table_cache.pop(chat_id, None)

def _store_in_cache(chat_id: str, rows: List[Dict[str, Any]]) -> None:
    if not chat_id:
        return
    if chat_id in _in_memory_table_cache:
        _in_memory_table_cache.move_to_end(chat_id)
    else:
        if len(_in_memory_table_cache) >= MAX_CACHE_SESSIONS:
            _in_memory_table_cache.popitem(last=False)
    _in_memory_table_cache[chat_id] = rows

async def get_cached_rows(chat_id: str, chat_data: dict, chat_repo: Any = None) -> tuple[List[dict], Optional[str]]:
    """
    Returns (rows, error_note).
    Rows kept in memory for active sessions with LRU cap.
    """
    if chat_id and chat_id in _in_memory_table_cache:
        _in_memory_table_cache.move_to_end(chat_id)
        return _in_memory_table_cache[chat_id], None

    table_json = chat_data.get("table_data_json") if chat_data else None
    if table_json:
        try:
            rows = json.loads(table_json)
            if isinstance(rows, list) and len(rows) > 0:
                _store_in_cache(chat_id, rows)
                return rows, None
        except Exception as e:
            logger.warning(f"Failed to load table_data_json for {chat_id}: {e}")

    return [], "No table data found for this chat."

SPREADSHEET_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_spreadsheet_query",
            "description": "Calculates sums, averages (mean), counts, minimums, maximums, and range filters deterministically across spreadsheet rows. The chatbot never does math directly; always call this tool for calculations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric": {
                        "type": "string",
                        "description": "The column to aggregate (e.g. 'Sales', 'Revenue', 'Quantity', 'Profit')."
                    },
                    "op": {
                        "type": "string",
                        "enum": ["sum", "mean", "average", "min", "max", "count"],
                        "description": "The mathematical operation to perform."
                    },
                    "group_by": {
                        "type": ["string", "null"],
                        "description": "Optional column name to group results by (e.g. 'Region', 'Category'). Pass null if not grouping."
                    },
                    "filters": {
                        "type": ["array", "null"],
                        "description": "Optional list of row filter criteria. Pass null or empty list if no filters.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "col": {"type": "string", "description": "Column name to filter on (e.g. 'Profit', 'Region')"},
                                "column": {"type": "string", "description": "Column name alias"},
                                "op": {"type": "string", "description": "Comparison operator: '=', '!=', '>', '<', '>=', '<=', 'between', 'in'"},
                                "operator": {"type": "string", "description": "Comparison operator alias"},
                                "val": {"description": "Filter threshold value (scalar or [min, max] list for 'between')"},
                                "value": {"description": "Filter threshold value alias"}
                            }
                        }
                    }
                },
                "required": ["metric", "op"]
            }
        }
    }
]

def format_calculation_summary(payload: Dict[str, Any]) -> str:
    """
    Formats a tool calculation payload into clear narration.
    Treats None results as 'no matching rows'.
    """
    if not payload:
        return "No calculation results available."
    if payload.get("error"):
        return f"Calculation could not be completed: {payload['error']}"

    metric = payload.get("metric", "value")
    op = payload.get("op", "calculation")
    result = payload.get("result")
    row_count = payload.get("row_count", 0)

    if result is None:
        return f"The {op} of '{metric}' returned no matching rows."

    if isinstance(result, dict):
        parts = []
        for k, v in result.items():
            v_str = "no matching rows" if v is None else f"{v:,.2f}" if isinstance(v, (int, float)) else str(v)
            parts.append(f"{k}: {v_str}")
        return f"The {op} of '{metric}' by group is: {', '.join(parts)} ({row_count} rows evaluated)."

    if isinstance(result, (int, float)):
        return f"The calculated {op} of '{metric}' across {row_count} matching rows is {result:,.2f}."

    return f"Calculation result for {metric} ({op}): {result}."

def format_tool_payloads_summary(payloads: List[Dict[str, Any]]) -> str:
    """
    Combines summaries of multiple tool payloads into a unified explanation.
    """
    if not payloads:
        return "Analysis complete."
    summaries = [format_calculation_summary(p) for p in payloads]
    return "\n\n".join(summaries)

class SpreadsheetAnalyticsWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.SPREADSHEET_ANALYTICS
    schema_class = SpreadsheetAnalyticsSchema
    tool_name = "update_spreadsheet_model"
    tool_description = "Records modeled variables, outliers, forecast trends, and sensitivity parameters."
    ingestion_config = IngestionConfig(
        parent_chunk_size=1200,
        parent_chunk_overlap=200,
        child_chunk_size=300,
        child_chunk_overlap=50
    )
    retrieval_config = RetrievalConfig(
        top_k=4,
        retrieval_mode="HYBRID",
        retrieval_granularity="PARENT",
        rrf_k=60,
        weight_override=0.30
    )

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
        """Extracts dataset parameters, baseline forecast, and outliers during background upload."""
        try:
            if table_data is not None and len(table_data) > 0:
                sheet_metrics = analyze_spreadsheet_data(structured_rows=table_data)
            else:
                sheet_metrics = analyze_spreadsheet_data(raw_text=full_text)

            tornado_chart, base_outcome = compute_sensitivity_analysis(
                sheet_metrics["variables"],
                target_metric=sheet_metrics.get("target_metric", ""),
                correlations=sheet_metrics.get("correlations", {})
            )
            monte_carlo_dist = run_monte_carlo(sheet_metrics["variables"], sheet_metrics.get("distribution"))

            logger.info(f"SpreadsheetAnalytics on_upload completed: {len(sheet_metrics['variables'])} variables, {len(sheet_metrics['outliers'])} outliers.")
            return {
                "variables": sheet_metrics["variables"],
                "outliers": sheet_metrics["outliers"],
                "total_outliers": sheet_metrics.get("total_outliers", len(sheet_metrics["outliers"])),
                "forecast": sheet_metrics["forecast"],
                "target_metric": sheet_metrics.get("target_metric", ""),
                "baseline_total": sheet_metrics.get("baseline_total", 0.0),
                "summary_stats": sheet_metrics.get("summary_stats", {}),
                "correlations": sheet_metrics.get("correlations", {}),
                "distribution": sheet_metrics.get("distribution", {}),
                "trend": sheet_metrics.get("trend", []),
                "trend_type": sheet_metrics.get("trend_type", "row_order"),
                "trend_label": sheet_metrics.get("trend_label", "Row Order (Sequential)"),
                "tornado_chart": tornado_chart,
                "outcome_metric": sheet_metrics.get("baseline_total", base_outcome),
                "monte_carlo_distribution": monte_carlo_dist,
                "row_meta": row_meta or {"total_rows": len(table_data) if table_data else 0, "ingested_rows": len(table_data) if table_data else 0, "is_capped": False},
                "assumption_log": [{"time": datetime.now().strftime("%H:%M"), "event": "Dataset parsed & model parameters initialized."}]
            }
        except Exception as e:
            logger.error(f"SpreadsheetAnalytics.on_upload failed: {e}")
            return {
                "variables": [],
                "outliers": [],
                "forecast": {},
                "target_metric": "",
                "baseline_total": 0.0,
                "summary_stats": {},
                "correlations": {},
                "distribution": {},
                "trend": [],
                "tornado_chart": [],
                "outcome_metric": 0.0,
                "monte_carlo_distribution": [],
                "assumption_log": []
            }

    async def on_delete(self, chat_id: str) -> None:
        """Purge cached spreadsheet data for this session."""
        clear_table_cache(chat_id)

    async def handle_custom_command(
        self,
        question: str,
        chat_id: str,
        existing_results: dict,
        req: Any = None
    ) -> Optional[Dict[str, Any]]:
        """Handles /tweak slider updates and /goal_seek interactive solvers."""
        if question.startswith("/tweak "):
            try:
                cmd_data = json.loads(question[len("/tweak "):].strip())
                var_name = cmd_data.get("name")
                var_val = float(cmd_data.get("value"))

                variables = existing_results.get("variables", [])
                for var in variables:
                    if var.get("name") == var_name:
                        var["value"] = var_val
                        break
                existing_results["variables"] = variables

                now_str = datetime.now().strftime("%H:%M")
                assumption_log = existing_results.get("assumption_log", [])
                assumption_log.insert(0, {"time": now_str, "event": f"Variable '{var_name}' set to {var_val:.2f}"})
                existing_results["assumption_log"] = assumption_log[:10]

                # Recalculate sensitivity & Monte Carlo
                tornado_chart, base_outcome = compute_sensitivity_analysis(variables)
                monte_carlo_dist = run_monte_carlo(variables)
                existing_results["tornado_chart"] = tornado_chart
                existing_results["outcome_metric"] = base_outcome
                existing_results["monte_carlo_distribution"] = monte_carlo_dist

                return {
                    "answer": "",
                    "sources": [],
                    "token_count": 0,
                    "citations": [],
                    "suggestions": [],
                    "variables": variables,
                    "tornado_chart": tornado_chart,
                    "outcome_metric": base_outcome,
                    "monte_carlo_distribution": monte_carlo_dist,
                    "assumption_log": existing_results["assumption_log"],
                    "_updated_results": existing_results
                }
            except Exception as e:
                logger.error(f"Error handling /tweak command: {e}")
                return None

        if question.startswith("/goal_seek "):
            try:
                cmd_data = json.loads(question[len("/goal_seek "):].strip())
                target_var = cmd_data.get("variable")
                target_outcome = float(cmd_data.get("target"))

                variables = existing_results.get("variables", [])
                base_outcome = existing_results.get("outcome_metric", 0.0)

                solved_val = solve_goal_seek(variables, base_outcome, target_var, target_outcome)
                if solved_val is not None:
                    current_val = next((v.get("value", 1.0) for v in variables if v.get("name") == target_var), 1.0)
                    answer_text = f"🎯 **Goal Seek Solved!** To reach your target outcome of **${target_outcome:,.2f}**, variable **'{target_var}'** must be set to **{solved_val:,.2f}** (currently: {current_val:,.2f})."
                else:
                    answer_text = f"Goal seek could not converge on variable '{target_var}'."

                return {
                    "answer": answer_text,
                    "sources": [],
                    "token_count": 0,
                    "citations": [],
                    "suggestions": [],
                    "_updated_results": existing_results
                }
            except Exception as e:
                logger.error(f"Error handling /goal_seek command: {e}")
                return None

        return None

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        ctx = state.get("context", "")
        chat_data = state.get("chat_data")
        if chat_data and chat_data.get("analysis_results_json"):
            try:
                parsed = json.loads(chat_data["analysis_results_json"])
                col_profiles = parsed.get("column_profiles", [])
                vars_list = [v.get("name") for v in parsed.get("variables", []) if v.get("name")]
                t_label = parsed.get("trend_label", "")

                if col_profiles:
                    schema_lines = ["[Dataset Columns & Formats:"]
                    for cp in col_profiles:
                        c_name = cp.get("name")
                        c_type = cp.get("type")
                        c_fmt = cp.get("format")
                        c_det = cp.get("details", "")
                        if c_type == "date" and c_fmt:
                            schema_lines.append(f"- {c_name}: date (format: {c_fmt})")
                        elif c_type == "number":
                            schema_lines.append(f"- {c_name}: number ({c_det})")
                        elif c_type == "category":
                            schema_lines.append(f"- {c_name}: category ({c_det})")
                        else:
                            schema_lines.append(f"- {c_name}: {c_type}")
                    if t_label:
                        schema_lines.append(f"Structure: {t_label}")
                    schema_lines.append("]")
                    ctx = ctx + "\n\n" + "\n".join(schema_lines)
                elif vars_list:
                    schema_note = f"\n\n[Dataset Schema Profile: Numeric Columns: {', '.join(vars_list)}; Structure: {t_label}]"
                    ctx = ctx + schema_note
            except Exception:
                pass

        prompt = PromptTemplate(template=SANDBOX_PROMPT, input_variables=["context", "question", "history"])
        formatted_prompt = prompt.format(
            context=ctx,
            question=state["question"],
            history=history_text
        )
        return formatted_prompt, 0.1, 2048

    async def _run_tool_pipeline(
        self,
        llm: Any,
        messages: List[Dict[str, Any]],
        rows: List[Dict[str, Any]],
        fallback_warning: Optional[str],
        row_meta: Dict[str, Any],
        temperature: float,
        max_tokens: int,
        all_payloads: Optional[List[Dict[str, Any]]] = None
    ) -> tuple[List[Dict[str, Any]], Optional[Dict[str, Any]], str, str]:
        """
        Executes multi-step tool calls up to 3 turns and 6 total tool calls.
        Measures query time in ms (Condition 4).
        Appends Condition 5 truncation note if applicable.
        """
        MAX_TURNS = 3
        MAX_CALLS = 6
        turns_made = 0
        total_calls_made = 0
        last_tool_payload = None
        final_content = ""
        cap_note = ""
        if row_meta.get("is_capped") or row_meta.get("total_rows", 0) > 50000:
            tot = row_meta.get("total_rows", 50000)
            cap_note = f"\n\n*(Note: Calculation based on the first 50,000 of {tot:,} rows)*"

        while turns_made < MAX_TURNS and total_calls_made < MAX_CALLS:
            try:
                response = await llm.groq_client.chat.completions.create(
                    model=llm.model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=SPREADSHEET_TOOLS,
                    tool_choice="auto"
                )
            except Exception as call_err:
                logger.warning(f"Groq tool call request error: {call_err}")
                err_str = str(call_err).lower()
                if "rate limit" in err_str or "429" in err_str:
                    await asyncio.sleep(2.5)
                    try:
                        response = await llm.groq_client.chat.completions.create(
                            model=llm.model_name,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            tools=SPREADSHEET_TOOLS,
                            tool_choice="auto"
                        )
                    except Exception as retry_err:
                        logger.error(f"Groq tool call retry failed: {retry_err}")
                        break
                else:
                    break

            if not hasattr(response, "choices"):
                break

            choice = response.choices[0]
            msg = choice.message
            tool_calls = getattr(msg, "tool_calls", None)

            if not tool_calls:
                final_content = getattr(msg, "content", "") or ""
                break

            turns_made += 1
            remaining_calls = MAX_CALLS - total_calls_made
            tool_calls_to_run = tool_calls[:remaining_calls]

            assistant_tool_calls = []
            for idx, tc in enumerate(tool_calls_to_run):
                tc_id = getattr(tc, "id", None) or f"call_{idx}"
                assistant_tool_calls.append({
                    "id": tc_id,
                    "type": "function",
                    "function": {
                        "name": getattr(tc.function, "name", "run_spreadsheet_query"),
                        "arguments": getattr(tc.function, "arguments", "{}")
                    }
                })

            assistant_msg = {
                "role": "assistant",
                "content": getattr(msg, "content", None) or "",
                "tool_calls": assistant_tool_calls
            }
            messages.append(assistant_msg)

            for idx, tc in enumerate(tool_calls_to_run):
                tc_id = getattr(tc, "id", None) or f"call_{idx}"
                fn_name = getattr(tc.function, "name", "")
                fn_args_raw = getattr(tc.function, "arguments", "{}")
                parse_err = None
                args = None
                try:
                    args = json.loads(fn_args_raw) if isinstance(fn_args_raw, str) else fn_args_raw
                except Exception as e:
                    parse_err = str(e)

                if parse_err:
                    tool_res = {
                        "error": f"invalid tool arguments: failed to parse JSON arguments ({parse_err})",
                        "result": None,
                        "row_count": 0
                    }
                elif not isinstance(args, dict):
                    tool_res = {
                        "error": "invalid tool arguments: arguments must be a JSON object",
                        "result": None,
                        "row_count": 0
                    }
                elif fn_name == "run_spreadsheet_query":
                    metric_arg = args.get("metric") or args.get("column")
                    op_arg = args.get("op") or args.get("operation")
                    if not metric_arg:
                        tool_res = {
                            "error": "invalid tool arguments: missing required argument 'metric'",
                            "result": None,
                            "row_count": 0
                        }
                    elif not op_arg:
                        tool_res = {
                            "error": "invalid tool arguments: missing required argument 'op'",
                            "result": None,
                            "row_count": 0
                        }
                    elif not rows and fallback_warning:
                        tool_res = {"error": fallback_warning, "result": 0.0, "row_count": 0}
                    else:
                        t_start = time.perf_counter()
                        query_res = evaluate_query(
                            rows,
                            metric=metric_arg,
                            op=op_arg,
                            group_by=args.get("group_by"),
                            filters=args.get("filters")
                        )
                        elapsed_ms = (time.perf_counter() - t_start) * 1000
                        query_res["query_time_ms"] = round(elapsed_ms, 2)
                        if cap_note:
                            query_res["truncation_notice"] = f"Calculation based on first 50,000 of {row_meta.get('total_rows', 50000):,} rows"
                        tool_res = query_res
                        last_tool_payload = query_res
                        if all_payloads is not None:
                            all_payloads.append(query_res)
                        logger.info(f"Spreadsheet calculator query executed in {elapsed_ms:.2f} ms: {tool_res}")
                else:
                    tool_res = {"error": f"Unknown tool '{fn_name}'"}

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(tool_res)
                })

            total_calls_made += len(tool_calls_to_run)
            if total_calls_made >= MAX_CALLS:
                break

        return messages, last_tool_payload, cap_note, final_content

    @staticmethod
    def flatten_tool_pipeline_messages(
        state: Dict[str, Any],
        history_text: str,
        all_payloads: List[Dict[str, Any]],
        last_tool_payload: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Flattens tool execution results into a clean, dedicated explanation prompt.
        Eliminates tool calling directives so Groq never attempts a tool call during explanation streaming.
        """
        payloads = all_payloads if all_payloads else ([last_tool_payload] if last_tool_payload else [])
        question = state.get("question", "")
        summary = format_tool_payloads_summary(payloads) if payloads else "No tool calculations were executed."
        explanation_prompt = (
            f"You are the Quantitative Spreadsheet Analyst. The user asked the following question about their spreadsheet data:\n\n"
            f"Question: {question}\n\n"
            f"History:\n{history_text}\n\n"
            f"[Spreadsheet Calculation Results from Python Engine]:\n"
            f"{summary}\n\n"
            f"All required spreadsheet calculations have already been executed above. "
            f"Please explain these exact results to the user in clean, helpful prose. "
            f"Show the figures clearly. Do not perform math directly or invent numbers."
        )
        return [{"role": "user", "content": explanation_instruction}] if 'explanation_instruction' in locals() else [{"role": "user", "content": explanation_prompt}]

    async def stream_chat(
        self,
        state: Dict[str, Any],
        history_text: str
    ):
        """Streams analytical explanations after executing Python calculator tools."""
        llm = state["llm_service"]
        chat_id = state.get("chat_id")
        chat_repo = state.get("chat_repo")
        chat_data = state.get("chat_data") or (await chat_repo.get_chat(chat_id) if chat_repo and chat_id else {})

        rows, fallback_warning = await get_cached_rows(chat_id, chat_data, chat_repo)

        analysis_json = chat_data.get("analysis_results_json") if chat_data else None
        row_meta = {}
        if analysis_json:
            try:
                row_meta = json.loads(analysis_json).get("row_meta", {})
            except Exception:
                pass

        formatted_prompt, temperature, max_tokens = self.build_chat_prompt(state, history_text)
        messages = [{"role": "user", "content": formatted_prompt}]

        all_payloads: List[Dict[str, Any]] = []
        updated_messages, last_tool_payload, cap_note, final_content = await self._run_tool_pipeline(
            llm, messages, rows, fallback_warning, row_meta, temperature, max_tokens, all_payloads=all_payloads
        )

        cap_note_yielded = False
        tokens_yielded = 0

        if final_content:
            yield final_content
            tokens_yielded += len(final_content)
        else:
            explanation_messages = self.flatten_tool_pipeline_messages(state, history_text, all_payloads, last_tool_payload)
            try:
                stream_response = await llm.groq_client.chat.completions.create(
                    model=llm.model_name,
                    messages=explanation_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream=True
                )
                async for chunk in stream_response:
                    if hasattr(chunk, "choices") and chunk.choices:
                        delta = getattr(chunk.choices[0], "delta", None)
                        content = getattr(delta, "content", "") if delta else ""
                        if content:
                            yield content
                            tokens_yielded += len(content)
            except Exception as stream_err:
                logger.error(f"Error streaming explanation from Groq: {stream_err}")
                raise stream_err

        # Zero-token streaming guard: emit computed fallback summary or error
        if tokens_yielded == 0:
            payloads_to_format = all_payloads if all_payloads else ([last_tool_payload] if last_tool_payload else [])
            if payloads_to_format:
                fallback_text = format_tool_payloads_summary(payloads_to_format)
                yield fallback_text
            else:
                raise RuntimeError("I could not generate an answer for this query. Please check your data or try rephrasing.")

        if cap_note and not cap_note_yielded:
            yield cap_note
            cap_note_yielded = True

    async def execute_chat(
        self,
        state: Dict[str, Any],
        history_text: str
    ) -> Dict[str, Any]:
        """Executes quantitative data scientist agent persona with native tool support."""
        llm = state["llm_service"]
        chat_id = state.get("chat_id")
        chat_repo = state.get("chat_repo")
        chat_data = state.get("chat_data") or (await chat_repo.get_chat(chat_id) if chat_repo and chat_id else {})

        rows, fallback_warning = await get_cached_rows(chat_id, chat_data, chat_repo)

        analysis_json = chat_data.get("analysis_results_json") if chat_data else None
        row_meta = {}
        if analysis_json:
            try:
                row_meta = json.loads(analysis_json).get("row_meta", {})
            except Exception:
                pass

        formatted_prompt, temperature, max_tokens = self.build_chat_prompt(state, history_text)
        messages = [{"role": "user", "content": formatted_prompt}]

        all_payloads: List[Dict[str, Any]] = []
        updated_messages, last_tool_payload, cap_note, final_content = await self._run_tool_pipeline(
            llm, messages, rows, fallback_warning, row_meta, temperature, max_tokens, all_payloads=all_payloads
        )

        tokens = 120
        if not final_content:
            explanation_messages = self.flatten_tool_pipeline_messages(messages, all_payloads, last_tool_payload)
            try:
                final_response = await llm.groq_client.chat.completions.create(
                    model=llm.model_name,
                    messages=explanation_messages,
                    temperature=temperature,
                    max_tokens=max_tokens
                )
                choice = final_response.choices[0]
                msg = choice.message
                final_content = getattr(msg, "content", "") or ""
                tokens = final_response.usage.total_tokens if hasattr(final_response, "usage") and final_response.usage else 120
            except Exception as e:
                logger.warning(f"Error obtaining final response from Groq: {e}")
                payloads_to_format = all_payloads if all_payloads else ([last_tool_payload] if last_tool_payload else [])
                final_content = format_tool_payloads_summary(payloads_to_format)

        clean_answer, parsed_data = self.extract_fallback_payload(final_content)
        if cap_note and cap_note not in clean_answer:
            clean_answer += cap_note

        res = {
            "answer": clean_answer,
            "token_count": tokens
        }
        if last_tool_payload:
            res["tool_payload"] = last_tool_payload
        elif parsed_data:
            res["tool_payload"] = parsed_data
        return res

    async def post_process_chat(
        self,
        question: str,
        answer: str,
        json_data: dict,
        existing_results: dict,
        req: Any = None
    ) -> Dict[str, Any]:
        """Updates tabular variables, sensitivity sweeps, and Monte Carlo forecasts."""
        if isinstance(json_data, dict):
            if "variables" in json_data and isinstance(json_data["variables"], list):
                valid_vars = [
                    v for v in json_data["variables"]
                    if isinstance(v, dict) and v.get("name") and str(v["name"]).strip()
                ]
                if valid_vars:
                    existing_results["variables"] = valid_vars

            if "outliers" in json_data and isinstance(json_data["outliers"], list):
                valid_outliers = [
                    o for o in json_data["outliers"]
                    if isinstance(o, dict) and o.get("description") and str(o["description"]).strip()
                ]
                if valid_outliers:
                    existing_results["outliers"] = valid_outliers

            if "forecast" in json_data and isinstance(json_data["forecast"], dict):
                existing_results["forecast"] = json_data["forecast"]

        variables = existing_results.get("variables", [])
        if variables:
            tornado_chart, base_outcome = compute_sensitivity_analysis(variables)
            monte_carlo_dist = run_monte_carlo(variables)
            existing_results["tornado_chart"] = tornado_chart
            existing_results["outcome_metric"] = base_outcome
            existing_results["monte_carlo_distribution"] = monte_carlo_dist

        return existing_results
