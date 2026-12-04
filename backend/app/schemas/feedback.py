"""Structured feedback schemas with independent feedback visibility metadata."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.models.enums import RecommendationType


class FeedbackCreate(BaseModel):
    technical_knowledge: int = Field(ge=1, le=5)
    communication_skills: int = Field(ge=1, le=5)
    problem_solving_ability: int = Field(ge=1, le=5)
    team_cultural_fit: int = Field(ge=1, le=5)
    recommendation: RecommendationType
    comments: str = Field(min_length=5, max_length=4000)


class FeedbackOut(BaseModel):
    id: int
    interview_id: int
    interviewer_id: int
    interviewer_name: str
    interviewer_title: str
    technical_knowledge: int
    communication_skills: int
    problem_solving_ability: int
    team_cultural_fit: int
    overall_score: float
    recommendation: RecommendationType
    comments: str
    submitted_at_utc: datetime
    submitted_at_ist: str

    model_config = {"from_attributes": True}


class InterviewFeedbackBundleOut(BaseModel):
    interview_id: int
    interview_title: str
    candidate_name: str
    interview_status: str
    can_view_peer_feedback: bool
    viewer_has_submitted: bool
    locked_reason: Optional[str] = None
    total_participants: int
    submitted_count: int
    feedbacks: list[FeedbackOut] = Field(default_factory=list)
    aggregate_average: Optional[float] = None
