from pydantic import BaseModel, Field, ConfigDict
from typing import List, Dict, Any, Optional

class StarFeedbackItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: int = Field(default=1, description="Sequential feedback ID")
    criteria: str = Field(description="EXACT KEY 'criteria': Situation, Task, Action, or Result")
    pass_status: bool = Field(default=True, alias="pass", description="EXACT KEY 'pass': True if satisfactory, False if needs improvement")
    comment: str = Field(description="EXACT KEY 'comment': Specific coaching critique")
    rewrite_suggestion: Optional[str] = Field(default=None, description="Suggested STAR phrasing counter-proposal")

class StarTargetItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = Field(default=1, description="Target scenario sequential ID")
    topic: str = Field(description="Core project or role topic from CV")
    target_situation: str = Field(description="Key challenge or context to highlight")
    coaching_tip: str = Field(description="STAR preparation recommendation")

class ConsistencyFlagItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim: str = Field(description="EXACT KEY 'claim': Candidate statement or claim from CV")
    status: str = Field(default="FLAG", description="VERIFIED or FLAG")
    citation: Optional[str] = Field(default=None, description="Source page reference like '[p.1]'")

class ATSSectionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    section: str = Field(description="Section name")
    present: bool = Field(default=True, description="Whether section was found in CV")

class ATSChecklist(BaseModel):
    model_config = ConfigDict(extra="ignore")

    score: int = Field(default=80, ge=0, le=100, description="Overall ATS structure score")
    sections: List[ATSSectionItem] = Field(default_factory=list, description="Section presence checklist")
    missing_sections: List[str] = Field(default_factory=list, description="Missing required section titles")
    missing_contact: bool = Field(default=False, description="True if contact information is missing")
    non_linear_warning: bool = Field(default=False, description="True if multi-column layout detected")
    encoding_warning: bool = Field(default=False, description="True if non-standard character encoding detected")
    metrics_found: int = Field(default=0, description="Count of quantified metric values found")
    recommendation: str = Field(default="", description="Formatting advice for ATS compatibility")

class ExperienceGapItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(description="Gap title or missing competency")
    severity: str = Field(default="CRITICAL", description="CRITICAL or MINOR")
    rationale: str = Field(default="", description="Why this gap matters for senior roles")

class CVAnalysisSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    strengths: List[str] = Field(default_factory=list, description="Verified strengths from resume")
    gaps: List[ExperienceGapItem] = Field(default_factory=list, description="Identified qualification gaps")
    vague_claims: List[str] = Field(default_factory=list, description="Claims lacking quantitative metrics")

class InterviewSimulatorSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    audit_status: str = Field(default="ok", description="'ok' | 'failed' | 'pending'")
    seniority_tier: str = Field(default="Candidate", description="Assessed seniority level")
    ats_checklist: ATSChecklist = Field(default_factory=ATSChecklist, description="Verified ATS criteria")
    cv_analysis: CVAnalysisSchema = Field(default_factory=CVAnalysisSchema, description="Structural breakdown and gaps")
    star_targets: List[StarTargetItem] = Field(default_factory=list, description="Pre-populated STAR target scenarios from CV")
    star_feedback: List[StarFeedbackItem] = Field(default_factory=list, description="STAR structured coaching evaluations")
    consistency_flags: List[ConsistencyFlagItem] = Field(default_factory=list, description="Timeline or resume claim inconsistencies")
    scores_history: List[Dict[str, Any]] = Field(default_factory=list, description="Scores trajectory across consecutive interview rounds")
