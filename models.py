from pydantic import BaseModel, Field
from typing import List, Optional


class IssueDraft(BaseModel):
    title: str
    description: str = ""
    priority: int = Field(default=0, ge=0, le=4)


class MilestoneDraft(BaseModel):
    name: str
    target_date: Optional[str] = None
    issues: List[IssueDraft] = []


class ProjectDraft(BaseModel):
    name: str
    description: str = ""
    milestones: List[MilestoneDraft] = []