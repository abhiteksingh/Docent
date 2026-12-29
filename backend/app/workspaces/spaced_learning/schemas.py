from pydantic import BaseModel, Field
from typing import List, Optional

class SpacedLearningSchema(BaseModel):
    flashcards: List[dict] = Field(default_factory=list, description="Flashcards, in the order to study them")
    cards_from_part: bool = Field(default=False, description="True if the cards were made from only part of a long file")
    exam_date: Optional[str] = Field(default=None, description="Exam date YYYY-MM-DD")
