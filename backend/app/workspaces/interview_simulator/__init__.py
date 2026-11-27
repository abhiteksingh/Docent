import logging
import json
from typing import List, Dict, Any, Optional
from groq import AsyncGroq
from langchain_core.prompts import PromptTemplate

from backend.app.config.settings import settings
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.types import WorkspaceType
from backend.app.config.workspace_registry import IngestionConfig, RetrievalConfig
from backend.app.workspaces.interview_simulator.prompts import DETECTIVE_PROMPT, INITIAL_CV_AUDIT_PROMPT
from backend.app.workspaces.interview_simulator.ats import (
    check_ats_structure,
    classify_seniority_tier,
    calculate_confidence_ratio
)

from backend.app.workspaces.interview_simulator.schemas import (
    InterviewSimulatorSchema,
    CVAnalysisSchema,
    StarTargetItem,
    StarFeedbackItem,
    ConsistencyFlagItem
)

logger = logging.getLogger(__name__)

class InterviewSimulatorWorkspace(BaseWorkspace):
    workspace_type = WorkspaceType.INTERVIEW_SIMULATOR
    schema_class = InterviewSimulatorSchema
    tool_name = "update_interview_scorecard"
    tool_description = "Records ATS analysis, candidate seniority tier, STAR feedback, and scores history."
    ingestion_config = IngestionConfig(
        parent_chunk_size=800,
        parent_chunk_overlap=150,
        child_chunk_size=150,
        child_chunk_overlap=30
    )
    retrieval_config = RetrievalConfig(
        top_k=3,
        retrieval_mode="HYBRID",
        retrieval_granularity="DOCUMENT",
        rrf_k=60,
        weight_override=0.60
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
        """Runs background ATS compliance scan and initial LLM candidate experience audit."""
        # 1. Deterministic Python metrics (0 LLM tokens, guaranteed to run)
        try:
            ats_checklist = check_ats_structure(full_text)
            seniority_tier = classify_seniority_tier(full_text)
        except Exception as e:
            logger.error(f"InterviewSimulator Python ATS scan failed: {e}")
            ats_checklist = {
                "score": 70,
                "sections": [],
                "missing_sections": [],
                "missing_contact": False,
                "non_linear_warning": False,
                "encoding_warning": False,
                "metrics_found": 0,
                "recommendation": "Parsed"
            }
            seniority_tier = "Candidate"

        fallback_result = {
            "audit_status": "ok",
            "seniority_tier": seniority_tier,
            "ats_checklist": ats_checklist,
            "cv_analysis": {
                "strengths": [
                    "Identified relevant professional background.",
                    "Demonstrated foundational core competencies."
                ],
                "gaps": [
                    {
                        "label": "Quantified Metrics",
                        "severity": "MINOR",
                        "rationale": "Add specific throughput, latency, or revenue impact numbers to strengthen bullet points."
                    }
                ],
                "vague_claims": []
            },
            "star_targets": [
                {
                    "id": 1,
                    "topic": "Key Achievement",
                    "target_situation": "Describe a major challenge overcome during a recent project.",
                    "coaching_tip": "Structure the narrative using Situation, Task, Action, Result with clear metrics."
                }
            ],
            "star_feedback": [],
            "consistency_flags": [],
            "scores_history": []
        }

        # 2. Run single-pass initial CV audit via LLM with untrusted context isolation
        try:
            cv_snippet = full_text[:10000] if full_text else ""
            if not cv_snippet.strip():
                fallback_result["audit_status"] = "ok"
                return fallback_result

            groq_client = AsyncGroq(api_key=settings.groq_api_key)
            formatted_prompt = INITIAL_CV_AUDIT_PROMPT.format(cv_text=cv_snippet)

            parsed_audit = None
            for attempt in range(2):
                try:
                    raw_res = await groq_client.chat.completions.create(
                        model=settings.llm_model,
                        messages=[{"role": "user", "content": formatted_prompt}],
                        temperature=0.2,
                        response_format={"type": "json_object"}
                    )
                    res_content = raw_res.choices[0].message.content.strip()
                    parsed_audit = json.loads(res_content)
                    break
                except Exception as attempt_err:
                    logger.warning(f"Initial CV audit attempt {attempt + 1} failed: {attempt_err}")

            if parsed_audit and isinstance(parsed_audit, dict):
                cv_analysis = parsed_audit.get("cv_analysis", {})
                star_targets = parsed_audit.get("star_targets", [])

                # Validate with Pydantic schemas
                try:
                    validated_cv = CVAnalysisSchema.model_validate(cv_analysis).model_dump()
                except Exception:
                    validated_cv = fallback_result["cv_analysis"]

                validated_targets = []
                if isinstance(star_targets, list):
                    for idx, target in enumerate(star_targets):
                        if isinstance(target, dict) and target.get("topic"):
                            target["id"] = idx + 1
                            try:
                                validated_targets.append(StarTargetItem.model_validate(target).model_dump())
                            except Exception:
                                pass

                logger.info(f"InterviewSimulator on_upload completed: ATS score={ats_checklist['score']}, Seniority={seniority_tier}")
                return {
                    "audit_status": "ok",
                    "seniority_tier": seniority_tier,
                    "ats_checklist": ats_checklist,
                    "cv_analysis": validated_cv if validated_cv.get("strengths") else fallback_result["cv_analysis"],
                    "star_targets": validated_targets if validated_targets else fallback_result["star_targets"],
                    "star_feedback": [],
                    "consistency_flags": [],
                    "scores_history": []
                }

            fallback_result["audit_status"] = "failed"
            return fallback_result

        except Exception as outer_err:
            logger.error(f"InterviewSimulator.on_upload LLM audit failed gracefully: {outer_err}")
            fallback_result["audit_status"] = "failed"
            return fallback_result

    def build_chat_prompt(self, state: Dict[str, Any], history_text: str) -> tuple[str, float, int]:
        prompt = PromptTemplate(template=DETECTIVE_PROMPT, input_variables=["context", "question", "history"])
        formatted_prompt = prompt.format(
            context=state["context"],
            question=state["question"],
            history=history_text
        )
        return formatted_prompt, 0.3, 2048

    async def execute_chat(
        self,
        state: Dict[str, Any],
        history_text: str
    ) -> Dict[str, Any]:
        """Executes the recruiter/interviewer agent persona with native tool support."""
        llm = state["llm_service"]
        formatted_prompt, temperature, max_tokens = self.build_chat_prompt(state, history_text)

        raw_response = await llm.groq_client.chat.completions.create(
            model=llm.model_name,
            messages=[{"role": "user", "content": formatted_prompt}],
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

    async def post_process_chat(
        self,
        question: str,
        answer: str,
        json_data: dict,
        existing_results: dict,
        req: Any = None
    ) -> Dict[str, Any]:
        """Computes verbal hedging confidence ratio and updates round scorecard history."""
        confidence_ratio = calculate_confidence_ratio(question)
        # Scaled to integer 0-100 so SVG chart displays properly without flatlining
        scaled_confidence = int(confidence_ratio * 100)
        scores_history = existing_results.get("scores_history", [])

        # Record interview round metrics
        clarity = 80
        depth = 80
        star_comp = 80
        if isinstance(json_data, dict) and "scores" in json_data and isinstance(json_data["scores"], dict):
            clarity = json_data["scores"].get("communication_clarity", 80)
            depth = json_data["scores"].get("technical_depth", 80)
            star_comp = json_data["scores"].get("star_completeness", 80)

        new_round = {
            "round": len(scores_history) + 1,
            "communication_clarity": clarity,
            "technical_depth": depth,
            "star_completeness": star_comp,
            "confidence_ratio": scaled_confidence
        }
        scores_history.append(new_round)
        existing_results["scores_history"] = scores_history

        if isinstance(json_data, dict):
            if "star_feedback" in json_data and isinstance(json_data["star_feedback"], list):
                valid_feedback = [
                    f for f in json_data["star_feedback"]
                    if isinstance(f, dict) and f.get("comment") and str(f["comment"]).strip()
                ]
                for idx, item in enumerate(valid_feedback):
                    item["id"] = idx + 1
                    if not item.get("criteria"):
                        item["criteria"] = "General"
                existing_results["star_feedback"] = valid_feedback

            if "consistency_flags" in json_data and isinstance(json_data["consistency_flags"], list):
                valid_flags = []
                for fl in json_data["consistency_flags"]:
                    if isinstance(fl, str) and fl.strip():
                        valid_flags.append({"claim": fl.strip(), "status": "FLAG", "citation": None})
                    elif isinstance(fl, dict) and fl.get("claim") and str(fl["claim"]).strip():
                        valid_flags.append({
                            "claim": str(fl["claim"]).strip(),
                            "status": fl.get("status", "FLAG"),
                            "citation": fl.get("citation")
                        })
                existing_results["consistency_flags"] = valid_flags

            if "cv_analysis" in json_data and isinstance(json_data["cv_analysis"], dict):
                existing_results["cv_analysis"] = json_data["cv_analysis"]

        if "ats_checklist" in existing_results and isinstance(json_data, dict):
            json_data["ats_checklist"] = existing_results["ats_checklist"]

        return existing_results

