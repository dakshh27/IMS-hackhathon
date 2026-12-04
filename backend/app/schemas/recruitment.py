"""Recruitment schemas: job roles, interviewers, candidates, booking tokens."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.enums import CandidateStage, InterviewType


class JobRoleCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    department: str = Field(min_length=2, max_length=120)
    level: str = Field(default="Senior", max_length=80)
    description: Optional[str] = None
    hiring_manager_id: Optional[int] = None


class JobRoleOut(BaseModel):
    id: int
    title: str
    department: str
    level: str
    description: Optional[str] = None
    hiring_manager_id: Optional[int] = None
    hiring_manager_name: Optional[str] = None
    is_active: bool

    model_config = {"from_attributes": True}


class InterviewerSummaryOut(BaseModel):
    id: int
    user_id: int
    full_name: str
    email: EmailStr
    department: str
    title: str
    skills: list[str]
    meeting_link: str
    default_duration_minutes: int
    is_accepting_interviews: bool
    available_slot_count: int = 0

    model_config = {"from_attributes": True}


class CandidateCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=40)
    job_role_id: int
    recruiter_id: Optional[int] = None
    assigned_interviewer_id: Optional[int] = None
    resume_url: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = None
    stage: CandidateStage = CandidateStage.NEW
    portal_password: Optional[str] = Field(default="Candidate@123", min_length=6, max_length=128)


class CandidateUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=40)
    job_role_id: Optional[int] = None
    recruiter_id: Optional[int] = None
    assigned_interviewer_id: Optional[int] = None
    resume_url: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = None
    stage: Optional[CandidateStage] = None
    is_archived: Optional[bool] = None


class BookingTokenCreate(BaseModel):
    interviewer_id: Optional[int] = None
    panel_interviewer_ids: list[int] = Field(default_factory=list)
    job_role_id: Optional[int] = None
    interview_type: InterviewType = InterviewType.TECHNICAL
    duration_minutes: int = 45
    expires_in_days: int = Field(default=14, ge=1, le=60)

    @field_validator("duration_minutes")
    @classmethod
    def validate_duration(cls, v: int) -> int:
        if v not in {30, 45, 60}:
            raise ValueError("duration_minutes must be 30, 45, or 60")
        return v


class BookingTokenOut(BaseModel):
    id: int
    token: str
    booking_url: str
    candidate_id: int
    candidate_name: Optional[str] = None
    interviewer_id: int
    interviewer_name: Optional[str] = None
    panel_interviewer_ids: list[int] = Field(default_factory=list)
    job_role_id: int
    job_role_title: Optional[str] = None
    interview_type: InterviewType
    duration_minutes: int
    interview_id: Optional[int] = None
    is_used: bool
    is_revoked: bool
    expires_at_utc: datetime
    expires_at_ist: str
    created_at_ist: str


class CandidateOut(BaseModel):
    id: int
    user_id: Optional[int] = None
    full_name: str
    email: EmailStr
    phone: Optional[str] = None
    job_role_id: int
    job_role_title: Optional[str] = None
    department: Optional[str] = None
    recruiter_id: int
    recruiter_name: Optional[str] = None
    assigned_interviewer_id: Optional[int] = None
    assigned_interviewer_name: Optional[str] = None
    resume_url: Optional[str] = None
    notes: Optional[str] = None
    stage: CandidateStage
    is_archived: bool
    latest_booking_url: Optional[str] = None
    latest_booking_token: Optional[str] = None
    created_at_ist: Optional[str] = None

    model_config = {"from_attributes": True}
