"""Booking, Interview, Rescheduling, and Cancellation schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from app.models.enums import InterviewStatus, InterviewType


class ParticipantOut(BaseModel):
    interviewer_id: int
    full_name: str
    email: str
    title: str
    is_lead: bool
    rsvp_status: str
    slot_id: Optional[int] = None
    has_submitted_feedback: bool = False


class PublicSlotOut(BaseModel):
    slot_id: Optional[int] = None
    interviewer_id: int
    interviewer_name: str
    start_at_utc: datetime
    end_at_utc: datetime
    start_at_ist: str
    end_at_ist: str
    date_ist: str
    time_range_ist: str
    duration_minutes: int
    is_panel_common: bool = False
    panel_interviewer_names: list[str] = Field(default_factory=list)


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
    needs_reschedule: bool = False
    conflict_details: list[str] = Field(default_factory=list)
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
    slot_id: Optional[int] = None
    start_at_utc: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_choice(self) -> "ConfirmBookingRequest":
        if self.slot_id is None and self.start_at_utc is None:
            raise ValueError("Provide either slot_id or start_at_utc")
        return self


class RescheduleBookingRequest(BaseModel):
    new_slot_id: Optional[int] = None
    new_start_at_utc: Optional[datetime] = None
    reason: Optional[str] = Field(default="Candidate requested reschedule", max_length=500)

    @model_validator(mode="after")
    def validate_choice(self) -> "RescheduleBookingRequest":
        if self.new_slot_id is None and self.new_start_at_utc is None:
            raise ValueError("Provide either new_slot_id or new_start_at_utc")
        return self


class CancelBookingRequest(BaseModel):
    reason: Optional[str] = Field(default="Cancelled by candidate", max_length=500)


class InterviewRescheduleRequest(BaseModel):
    new_slot_id: Optional[int] = None
    new_start_at_utc: Optional[datetime] = None
    reason: Optional[str] = Field(default="Rescheduled by coordinator", max_length=500)

    @model_validator(mode="after")
    def validate_choice(self) -> "InterviewRescheduleRequest":
        if self.new_slot_id is None and self.new_start_at_utc is None:
            raise ValueError("Provide either new_slot_id or new_start_at_utc")
        return self


class InterviewCancelRequest(BaseModel):
    reason: Optional[str] = Field(default="Interview cancelled", max_length=500)


class InterviewStatusUpdateRequest(BaseModel):
    status: InterviewStatus
    notes: Optional[str] = Field(default=None, max_length=1000)


class DirectInterviewCreateRequest(BaseModel):
    candidate_id: int
    slot_id: Optional[int] = None
    start_at_utc: Optional[datetime] = None
    panel_interviewer_ids: list[int] = Field(default_factory=list)
    interview_type: InterviewType = InterviewType.TECHNICAL
    notes: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_choice(self) -> "DirectInterviewCreateRequest":
        if self.slot_id is None and self.start_at_utc is None:
            raise ValueError("Provide either slot_id or start_at_utc")
        return self


class CommonSlotOut(BaseModel):
    slot_id: Optional[int] = None
    start_at_utc: datetime
    end_at_utc: datetime
    start_at_ist: str
    end_at_ist: str
    date_ist: str
    time_range_ist: str
    duration_minutes: int
    interviewer_ids: list[int]
    interviewer_names: list[str]


class PanelConflictDetailOut(BaseModel):
    interviewer_id: int
    interviewer_name: str
    is_available: bool
    reason: Optional[str] = None


class PanelInterviewStatusOut(BaseModel):
    interview_id: int
    needs_reschedule: bool
    unavailable_interviewers: list[PanelConflictDetailOut]
    participant_statuses: list[PanelConflictDetailOut]


class PanelBookDirectRequest(BaseModel):
    candidate_id: int
    interviewer_ids: list[int] = Field(min_length=2, max_length=6)
    start_at_utc: datetime
    duration_minutes: int = Field(default=60)
    interview_type: InterviewType = InterviewType.PANEL
    notes: Optional[str] = Field(default=None, max_length=1000)


class PanelCreateInviteRequest(BaseModel):
    candidate_id: int
    interviewer_ids: list[int] = Field(min_length=2, max_length=6)
    duration_minutes: int = Field(default=60)
    interview_type: InterviewType = InterviewType.PANEL
    expires_in_days: int = Field(default=14, ge=1, le=60)


class MarkPanelUnavailableRequest(BaseModel):
    interviewer_id: int
    reason: str = Field(default="Unavailable due to another meeting", max_length=255)


class PanelRescheduleRequest(BaseModel):
    new_slot_id: Optional[int] = None
    new_start_at_utc: Optional[datetime] = None
    reason: str = Field(default="Panel rescheduled", max_length=255)

    @model_validator(mode="after")
    def validate_target(self) -> "PanelRescheduleRequest":
        if self.new_slot_id is None and self.new_start_at_utc is None:
            raise ValueError("Provide either new_slot_id or new_start_at_utc")
        return self
