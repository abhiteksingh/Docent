import re
from typing import Dict, Any

FILLER_HEDGE_WORDS = [
    "maybe", "probably", "i think", "sort of", "kind of", "perhaps",
    "i guess", "basically", "actually", "honestly", "um", "uh", "you know"
]

_SORTED_HEDGE_PHRASES = sorted(FILLER_HEDGE_WORDS, key=len, reverse=True)
_HEDGE_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in _SORTED_HEDGE_PHRASES) + r")\b",
    re.IGNORECASE
)

ATS_REQUIRED_SECTIONS = [
    {"name": "Contact Information", "keywords": ["email", "phone", "linkedin", "github"]},
    {"name": "Work Experience", "keywords": ["experience", "employment", "work history", "professional experience"]},
    {"name": "Education", "keywords": ["education", "university", "bachelor", "master", "phd", "degree", "b.s.", "m.s."]},
    {"name": "Technical Skills", "keywords": ["skills", "technologies", "languages", "frameworks", "tools", "competencies"]},
    {"name": "Projects / Publications", "keywords": ["projects", "publications", "open source", "key achievements"]}
]

def check_ats_structure(full_text: str) -> Dict[str, Any]:
    """
    Performs ATS format compliance audit checking for required sections,
    measurable impact numbers, and clean formatting.
    """
    if not full_text:
        return {
            "score": 0,
            "sections": [{"section": sec["name"], "present": False} for sec in ATS_REQUIRED_SECTIONS],
            "missing_sections": [sec["name"] for sec in ATS_REQUIRED_SECTIONS],
            "missing_contact": True,
            "non_linear_warning": False,
            "encoding_warning": False,
            "metrics_found": 0,
            "recommendation": "Empty document text. Please upload a readable CV document."
        }

    text_lower = full_text.lower()
    checklist = []
    found_sections = 0
    missing_sections = []
    
    for sec in ATS_REQUIRED_SECTIONS:
        present = any(kw in text_lower for kw in sec["keywords"])
        if present:
            found_sections += 1
        else:
            missing_sections.append(sec["name"])
        checklist.append({
            "section": sec["name"],
            "present": present
        })
        
    metric_matches = re.findall(r"\b(\d+[\%kmb\+]?|\$\d+)\b", full_text)
    has_metrics = len(metric_matches) >= 3
    
    base_score = int((found_sections / len(ATS_REQUIRED_SECTIONS)) * 80)
    if has_metrics:
        base_score += 20

    missing_contact = "Contact Information" in missing_sections
    # REL-02: Exclude \x0c (form-feed) from control character check while flagging real corruption (\x00, \x07, etc.)
    encoding_warning = bool(re.search(r"[\ufffd\x00-\x08\x0b\x0e-\x1f]", full_text))
    non_linear_warning = bool(re.search(r"(\t|\s{5,})[^\n]+(\t|\s{5,})", full_text))
        
    return {
        "score": min(100, base_score),
        "sections": checklist,
        "missing_sections": missing_sections,
        "missing_contact": missing_contact,
        "non_linear_warning": non_linear_warning,
        "encoding_warning": encoding_warning,
        "metrics_found": len(metric_matches),
        "recommendation": "Well-formatted for ATS filters." if base_score >= 80 else "Add more quantifiable metrics (%) and ensure all standard headings are explicit."
    }

_EXEC_PATTERN = re.compile(
    r"\bprincipal\b(?!\s+component\b)|\bstaff\s+engineer\b|\bdirector\b|\bvp\b|\bchief\b|(?<!\bahead\s)\bhead\s+of\b",
    re.IGNORECASE
)
_SENIOR_PATTERN = re.compile(
    r"\blead\b|\bsenior\b(?!\s+secondary\b)|\bsr\.\b|\bsr\b|\barchitect\b|\b(?:[5-9]|\d{2,})\+\s*years\b",
    re.IGNORECASE
)
_MID_PATTERN = re.compile(
    r"\bmid-level\b|\bmid\s+level\b|\bsoftware\s+engineer\s+ii\b|\b[3-4]\+\s*years\b",
    re.IGNORECASE
)

def classify_seniority_tier(full_text: str) -> str:
    """
    Classifies resume seniority based on title keywords and career duration.
    Uses word boundaries and targeted lookarounds to avoid substring collisions.
    """
    if not full_text:
        return "Associate / Junior"
    if _EXEC_PATTERN.search(full_text):
        return "Executive / Principal"
    if _SENIOR_PATTERN.search(full_text):
        return "Senior"
    if _MID_PATTERN.search(full_text):
        return "Mid-Level"
    return "Associate / Junior"

def calculate_confidence_ratio(candidate_response: str) -> float:
    """
    Measures verbal hedging and filler density in candidate response.
    Returns 0.2 (high hedging / filler density) to 1.0 (assertive and direct).
    """
    if not candidate_response or not candidate_response.strip():
        return 1.0

    text_lower = candidate_response.lower()
    words = re.findall(r"\b\w+\b", text_lower)
    if not words:
        return 1.0
        
    hedge_matches = _HEDGE_PATTERN.findall(text_lower)
    hedge_count = len(hedge_matches)
    hedge_density = hedge_count / max(1.0, len(words) / 10.0)
    
    confidence = max(0.2, 1.0 - (hedge_density * 0.4))
    return round(confidence, 2)

