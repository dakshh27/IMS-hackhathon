"""Dashboard, status board, analytics, and comparison schemas."""

from typing import Optional

from pydantic import BaseModel

from app.schemas.booking import InterviewOut


class DashboardMetricsOut(BaseModel):
    total_candidates: int
    total_interviews: int
    scheduled_interviews: int
    upcoming_interviews: int
    completed_interviews: int
    feedback_pending_count: int
    cancelled_interviews: int
    rescheduled_interviews: int


class StatusBoardColumnOut(BaseModel):
    scheduled: list[InterviewOut]
    completed: list[InterviewOut]
    feedback_pending: list[InterviewOut]
    rescheduled: list[InterviewOut]
    cancelled: list[InterviewOut]


class DashboardOverviewOut(BaseModel):
    metrics: DashboardMetricsOut
    status_board: StatusBoardColumnOut
    interviews: list[InterviewOut]


class InterviewerWorkloadOut(BaseModel):
    interviewer_id: int
    interviewer_name: str
    title: str
    department: str
    total_assigned: int
    upcoming_count: int
    completed_count: int
    feedback_submitted_count: int
    feedback_pending_count: int
    available_slots_count: int


class CandidateComparisonRowOut(BaseModel):
    candidate_id: int
    candidate_name: str
    email: str
    job_role_title: str
    stage: str
    interviews_count: int
    feedback_count: int
    avg_technical: Optional[float] = None
    avg_communication: Optional[float] = None
    avg_problem_solving: Optional[float] = None
    avg_cultural_fit: Optional[float] = None
    overall_average: Optional[float] = None
    recommendations: list[str]
