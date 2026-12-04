"""Booking, Interview, Rescheduling, and Cancellation schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.models.enums import InterviewStatus, InterviewType


class ParticipantOut(BaseModel):
    interviewer_id: int
    full_name: str
    email: str
    title: str
    is_lead: bool
    rsvp_status: str
    has_submitted_feedback: bool = False


class PublicSlotOut(BaseModel):
    slot_id: int
    interviewer_id: int
    interviewer_name: str
    start_at_utc: datetime
    end_at_utc: datetime
    start_at_ist: str
    end_at_ist: str
    date_ist: str
    time_range_ist: str
    duration_minutes: int


class RescheduleHistoryOut(BaseModel):
    id: int
    previous_start_ist: str
    previous_end_ist: str
    new_start_ist: str
    new_end_ist: str
    changed_by_role: str
    reason: Optional[str] = None
    created_at_ist: str


class InterviewOut(BaseModel):
    id: int
    uid: str
    candidate_id: int
    candidate_name: str
    candidate_email: str
    job_role_id: int
    job_role_title: str
    recruiter_id: int
    recruiter_name: str
    primary_interviewer_id: int
    primary_interviewer_name: str
    slot_id: Optional[int] = None
    title: str
    interview_type: InterviewType
    scheduled_start_utc: datetime
    scheduled_end_utc: datetime
    scheduled_start_ist: str
    scheduled_end_ist: str
    date_ist: str
    time_range_ist: str
    duration_minutes: int
    meeting_link: str
    location: str
    status: InterviewStatus
    ics_sequence: int
    notes: Optional[str] = None
    cancelled_reason: Optional[str] = None
    participants: list[ParticipantOut] = Field(default_factory=list)
    feedback_count: int = 0
    expected_feedback_count: int = 1
    feedback_pending: bool = False
    rescheduling_history: list[RescheduleHistoryOut] = Field(default_factory=list)


class PublicBookingContextOut(BaseModel):
    token: str
    candidate_name: str
    candidate_email_masked: str
    job_role_title: str
    department: str
    interviewer_name: str
    interviewer_title: str
    panel_interviewers: list[str] = Field(default_factory=list)
    interview_type: InterviewType
    duration_minutes: int
    expires_at_ist: str
    is_booked: bool
    is_revoked: bool
    is_expired: bool
    interview: Optional[InterviewOut] = None
    available_slots: list[PublicSlotOut] = Field(default_factory=list)


class ConfirmBookingRequest(BaseModel):
    slot_id: int
    notes: Optional[str] = Field(default=None, max_length=1000)


class RescheduleBookingRequest(BaseModel):
    new_slot_id: int
    reason: Optional[str] = Field(default="Candidate requested reschedule", max_length=500)


class CancelBookingRequest(BaseModel):
    reason: Optional[str] = Field(default="Cancelled by candidate", max_length=500)


class InterviewRescheduleRequest(BaseModel):
    new_slot_id: int
    reason: Optional[str] = Field(default="Rescheduled by coordinator", max_length=500)


class InterviewCancelRequest(BaseModel):
    reason: Optional[str] = Field(default="Interview cancelled", max_length=500)


class InterviewStatusUpdateRequest(BaseModel):
    status: InterviewStatus
    notes: Optional[str] = Field(default=None, max_length=1000)


class DirectInterviewCreateRequest(BaseModel):
    candidate_id: int
    slot_id: int
    panel_interviewer_ids: list[int] = Field(default_factory=list)
    interview_type: InterviewType = InterviewType.TECHNICAL
    notes: Optional[str] = Field(default=None, max_length=1000)
