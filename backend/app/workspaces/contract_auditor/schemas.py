from pydantic import BaseModel, Field
from typing import List, Optional

class ContractLine(BaseModel):
    text: str = Field(description="Lines copied from the contract by code")
    before: str = Field(default="", description="The line just before, because a sentence can start there")
    after: str = Field(default="", description="The line just after, because a sentence can end there")
    page: Optional[int] = Field(default=None, description="Page it starts on")
    filename: str = Field(default="", description="File it is in, when there are several")

class CheckItem(BaseModel):
    kind: str = Field(description="risk or contradiction")
    title: str = Field(description="The problem in a few words")
    why: str = Field(default="", description="What a risk could mean")
    wording: str = Field(default="", description="Suggested wording for a risk")
    lines: List[ContractLine] = Field(default_factory=list, description="The contract lines that show it")

class DateItem(BaseModel):
    when: str = Field(description="Date, deadline or notice period")
    what: str = Field(description="What happens or who must do what")
    lines: List[ContractLine] = Field(default_factory=list, description="The contract lines that say it")

class ContractAuditSchema(BaseModel):
    audit_status: Optional[str] = Field(default=None, description="Status of the automatic contract review")
    review_truncated: Optional[bool] = Field(default=None, description="Whether the automatic review did not read every line of the contract")
    checks: List[CheckItem] = Field(default_factory=list, description="Contradictions and risks to check")
    dates: List[DateItem] = Field(default_factory=list, description="Dates, deadlines and notice periods")
