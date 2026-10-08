from enum import Enum
from typing import Optional

class WorkspaceType(str, Enum):
    GENERAL_WORKSPACE = "general-workspace"
    CONTRACT_AUDITOR = "contract-auditor"
    SPACED_LEARNING = "spaced-learning"
    SPREADSHEET_ANALYTICS = "spreadsheet-analytics"
    INTERVIEW_SIMULATOR = "interview-simulator"

    @classmethod
    def from_str(cls, value: Optional[str]) -> "WorkspaceType":
        if not value or not isinstance(value, str):
            raise ValueError(
                f"workspace_type is required. Valid options: {[e.value for e in cls]}"
            )
        val_clean = value.strip().lower()
        try:
            return cls(val_clean)
        except ValueError:
            raise ValueError(
                f"Unknown workspace_type: '{value}'. Valid options: {[e.value for e in cls]}"
            )
