from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional


class StarTargetItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = Field(default=1, description="Sequential question ID")
    topic: str = Field(description="CV line this question is about")
    target_situation: str = Field(description="Likely interview question tied to this CV line")
    coaching_tip: str = Field(description="What to prepare and highlight in your answer")


class ATSChecklist(BaseModel):
    model_config = ConfigDict(extra="ignore")

    missing_sections: List[str] = Field(default_factory=list, description="Missing required section titles")
    missing_contact: bool = Field(default=False, description="True if contact information is missing")
    non_linear_warning: bool = Field(default=False, description="True if multi-column layout detected")
    encoding_warning: bool = Field(default=False, description="True if non-standard character encoding detected")


class StrengthItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line: str = Field(description="CV line")
    reason: str = Field(description="What the line shows")


class VagueClaimItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line: str = Field(description="CV line")
    fix: str = Field(description="Question asking for the detail the line leaves out")


class CVAnalysisSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    strengths: List[StrengthItem] = Field(default_factory=list, description="Strong CV lines")
    vague_claims: List[VagueClaimItem] = Field(default_factory=list, description="CV lines that need more detail")


class JobMatchItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    requirement: str = Field(description="What the job wants")
    match: str = Field(description="'yes' | 'partly' | 'no' | 'unconfirmed'")
    line: str = Field(default="", description="CV line that shows it")
    question: str = Field(default="", description="Question about the missing part")
    practice: str = Field(default="", description="Interview question about this requirement")


class InterviewSimulatorSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    audit_status: str = Field(default="ok", description="'ok' | 'cannot_analyze' | 'failed' | 'pending'")
    context_truncated: bool = Field(default=False, description="True if CV text exceeded 32,000-char chat context limit")
    initial_review_truncated: Optional[bool] = Field(default=None, description="Whether the initial review covered only the first 10,000 characters")
    ats_checklist: ATSChecklist = Field(default_factory=ATSChecklist, description="Verified ATS criteria")
    cv_analysis: CVAnalysisSchema = Field(default_factory=CVAnalysisSchema, description="CV review: strong lines and lines that need more detail")
    star_targets: List[StarTargetItem] = Field(default_factory=list, description="Likely interview questions tied to specific CV lines")
    job_match: List[JobMatchItem] = Field(default_factory=list, description="Job requirements beside the CV lines that show them")
