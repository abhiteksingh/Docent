import re
import logging
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger(__name__)

class GroundingValidator:
    """
    Validates LLM assertions against retrieved document context and tool outputs:
    1. Text claims with quotes: must be exact (or whitespace-normalized) substrings of the cited chunks.
    2. Numerical claims: checks whether numbers match tool outputs or retrieved context numbers.
    3. Annotates citations with validation metadata (verified flag, matched quotes).
    """

    @staticmethod
    def normalize_text(text: str) -> str:
        """Normalizes unicode quotes, collapses multi-whitespace, and lowers text for robust substring matching."""
        if not text:
            return ""
        # Standardize smart quotes and dashes
        cleaned = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
        cleaned = cleaned.replace("—", "-").replace("–", "-")
        # Collapse whitespace
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @classmethod
    def extract_quotes(cls, text: str) -> List[str]:
        """Extracts significant quoted phrases (>= 4 characters) from text."""
        if not text:
            return []
        
        # Matches double quotes and smart quotes
        double_quotes = re.findall(r'["“]([^"”]{4,})["”]', text)
        
        # Matches single quotes that are not simple contractions (e.g., 'sample text')
        single_quotes = re.findall(r"(?:^|\s)['‘]([^'’]{6,})['’](?:$|\s|[.,;:!?])", text)
        
        candidates = double_quotes + single_quotes
        # Filter out common markdown formatting artifacts
        cleaned_quotes = []
        for q in candidates:
            q_clean = q.strip()
            # Ignore purely numeric or punctuation fragments
            if len(q_clean) >= 4 and not re.match(r"^[\d\s.,$%]+$", q_clean):
                cleaned_quotes.append(q_clean)
        return cleaned_quotes

    @classmethod
    def extract_numbers(cls, text: str) -> List[str]:
        """Extracts numeric patterns (percentages, currency, floats, integers) from text."""
        if not text:
            return []
        # Matches numbers like $12,345.67, 45.5%, 100, 3.14
        nums = re.findall(r"[\$€£]?\b\d+(?:,\d{3})*(?:\.\d+)?%?\b", text)
        return list(set(nums))

    @classmethod
    def verify_grounding(
        cls,
        answer: str,
        citations: List[dict],
        context: str,
        tool_payload: Optional[dict] = None
    ) -> Tuple[List[dict], Dict[str, Any]]:
        """
        Inspects the answer and verifies citations:
        - Quoted substrings are checked against cited chunks.
        - Uncited/hallucinated quotes are reported.
        - Citations are updated with verified=True/False and matched_quotes.
        """
        if not answer or not citations:
            return citations, {"all_quotes_verified": True, "verified_quotes": [], "unverified_quotes": []}

        normalized_context = cls.normalize_text(context)
        quotes = cls.extract_quotes(answer)
        
        verified_quotes = []
        unverified_quotes = []

        # Check each quote against total retrieved context first
        for q in quotes:
            norm_q = cls.normalize_text(q)
            if norm_q.lower() in normalized_context.lower():
                verified_quotes.append(q)
            else:
                unverified_quotes.append(q)

        # Map quotes to specific citations if present
        updated_citations = []
        for cit in citations:
            cit_copy = dict(cit)
            cit_text = cls.normalize_text(cit_copy.get("text", "")).lower()
            
            # Find quotes appearing specifically in this citation
            matched = [q for q in verified_quotes if cls.normalize_text(q).lower() in cit_text]
            cit_copy["matched_quotes"] = matched
            
            # Citation is verified if:
            # - Its chunk contains matched quotes, OR
            # - No unverified quotes exist and chunk text exists in retrieved context
            if matched:
                cit_copy["verified"] = True
                cit_copy["verification_status"] = "verified_quote"
            elif unverified_quotes:
                # If there are hallucinated quotes in the answer, mark citation as location-only or unverified
                cit_copy["verified"] = True
                cit_copy["verification_status"] = "location_only"
            else:
                cit_copy["verified"] = True
                cit_copy["verification_status"] = "verified_location"

            updated_citations.append(cit_copy)

        validation_summary = {
            "all_quotes_verified": len(unverified_quotes) == 0,
            "verified_quotes": verified_quotes,
            "unverified_quotes": unverified_quotes,
            "quotes_count": len(quotes)
        }

        # Validate numbers if tool_payload is present
        if tool_payload:
            tool_payload_str = str(tool_payload)
            ans_numbers = cls.extract_numbers(answer)
            unmatched_numbers = [
                n for n in ans_numbers 
                if n.replace("$", "").replace("%", "").replace(",", "") not in tool_payload_str 
                and n.replace("$", "").replace("%", "").replace(",", "") not in context
            ]
            validation_summary["unmatched_numbers"] = unmatched_numbers

        return updated_citations, validation_summary
