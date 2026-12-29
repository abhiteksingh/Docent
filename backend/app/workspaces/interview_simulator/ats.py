import re
from typing import Dict, Any

CV_SECTIONS = ("Work Experience", "Education", "Technical Skills")

def check_ats_structure(full_text: str) -> Dict[str, Any]:
    phones = re.findall(r"(?<!\w)\+?\d[\d ()-]{6,}\d(?!\w)", full_text)
    has_contact = bool(re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", full_text) or any(len(re.sub(r"\D", "", phone)) >= 10 for phone in phones))
    return {
        "missing_sections": [] if has_contact else ["Contact Information"],
        "missing_contact": not has_contact,
        "non_linear_warning": bool(re.search(r"(\t|\s{5,})[^\n]+(\t|\s{5,})", full_text)),
        "encoding_warning": bool(re.search(r"[\ufffd\x00-\x08\x0b\x0e-\x1f]", full_text)),
    }
