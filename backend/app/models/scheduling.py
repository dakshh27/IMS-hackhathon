"""Availability, InterviewSlot, Interview, InterviewParticipant, BookingToken, and ReschedulingHistory models."""

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import AvailabilityType, InterviewStatus, InterviewType, SlotStatus
from app.utils.timezone import utc_now


class Availability(Base):
    __tablename__ = "availability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    availability_type: Mapped[AvailabilityType] = mapped_column(
        Enum(AvailabilityType, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        nullable=False,
    )
    specific_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    day_of_week: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    effective_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    interviewer: Mapped["Interviewer"] = relationship(back_populates="availabilities")
    slots: Mapped[list["InterviewSlot"]] = relationship(back_populates="availability")


class InterviewSlot(Base):
    __tablename__ = "interview_slots"
    __table_args__ = (
        UniqueConstraint(
            "interviewer_id",
            "start_at_utc",
            "duration_minutes",
            name="uq_slot_interviewer_start_dur",
        ),
        Index("ix_slot_interviewer_status_start", "interviewer_id", "status", "start_at_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    availability_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("availability.id", ondelete="SET NULL"), nullable=True
    )
    start_at_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    end_at_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[SlotStatus] = mapped_column(
        Enum(SlotStatus, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        default=SlotStatus.AVAILABLE,
        nullable=False,
        index=True,
    )
    block_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    interviewer: Mapped["Interviewer"] = relationship(back_populates="slots")
    availability: Mapped[Optional["Availability"]] = relationship(back_populates="slots")
    interviews: Mapped[list["Interview"]] = relationship(back_populates="slot")


class Interview(Base):
    __tablename__ = "interviews"
    __table_args__ = (
        UniqueConstraint("slot_id", "active_lock_key", name="uq_interview_active_slot"),
        Index("ix_interview_status_start", "status", "scheduled_start_utc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    candidate_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_roles.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    recruiter_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recruiters.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    primary_interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    slot_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interview_slots.id", ondelete="SET NULL"), nullable=True
    )
    # Set to 1 while interview holds the slot (scheduled/rescheduled); NULL when cancelled/completed.
    # Together with uq_interview_active_slot, guarantees at most one active booking per slot in MySQL/SQLite.
    active_lock_key: Mapped[Optional[int]] = mapped_column(Integer, default=1, nullable=True)

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    interview_type: Mapped[InterviewType] = mapped_column(
        Enum(InterviewType, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        default=InterviewType.TECHNICAL,
        nullable=False,
    )
    scheduled_start_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    scheduled_end_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    meeting_link: Mapped[str] = mapped_column(String(500), nullable=False)
    location: Mapped[str] = mapped_column(
        String(255), default="Virtual - InterviewFlow Meet", nullable=False
    )
    status: Mapped[InterviewStatus] = mapped_column(
        Enum(InterviewStatus, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        default=InterviewStatus.SCHEDULED,
        nullable=False,
        index=True,
    )
    ics_sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancelled_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    candidate: Mapped["Candidate"] = relationship(back_populates="interviews")
    job_role: Mapped["JobRole"] = relationship(back_populates="interviews")
    recruiter: Mapped["Recruiter"] = relationship(back_populates="interviews")
    primary_interviewer: Mapped["Interviewer"] = relationship(
        foreign_keys=[primary_interviewer_id]
    )
    slot: Mapped[Optional["InterviewSlot"]] = relationship(back_populates="interviews")
    participants: Mapped[list["InterviewParticipant"]] = relationship(
        back_populates="interview", cascade="all, delete-orphan"
    )
    feedbacks: Mapped[list["Feedback"]] = relationship(
        back_populates="interview", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        back_populates="interview", cascade="all, delete-orphan"
    )
    rescheduling_history: Mapped[list["ReschedulingHistory"]] = relationship(
        back_populates="interview", cascade="all, delete-orphan"
    )
    booking_tokens: Mapped[list["BookingToken"]] = relationship(back_populates="interview")


class InterviewParticipant(Base):
    __tablename__ = "interview_participants"
    __table_args__ = (
        UniqueConstraint(
            "interview_id", "interviewer_id", name="uq_participant_interview_interviewer"
        ),
        UniqueConstraint("slot_id", "active_lock_key", name="uq_participant_active_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    interview_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slot_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interview_slots.id", ondelete="SET NULL"), nullable=True
    )
    active_lock_key: Mapped[Optional[int]] = mapped_column(Integer, default=1, nullable=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rsvp_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    interview: Mapped["Interview"] = relationship(back_populates="participants")
    interviewer: Mapped["Interviewer"] = relationship(back_populates="participations")
    slot: Mapped[Optional["InterviewSlot"]] = relationship(foreign_keys=[slot_id])


class BookingToken(Base):
    __tablename__ = "booking_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    candidate_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="CASCADE"), nullable=False
    )
    panel_interviewer_ids: Mapped[Optional[list[int]]] = mapped_column(JSON, nullable=True)
    job_role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_roles.id", ondelete="CASCADE"), nullable=False
    )
    interview_type: Mapped[InterviewType] = mapped_column(
        Enum(InterviewType, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        default=InterviewType.TECHNICAL,
        nullable=False,
    )
    duration_minutes: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    interview_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interviews.id", ondelete="SET NULL"), nullable=True
    )
    is_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at_utc: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    candidate: Mapped["Candidate"] = relationship(back_populates="booking_tokens")
    interviewer: Mapped["Interviewer"] = relationship(foreign_keys=[interviewer_id])
    job_role: Mapped["JobRole"] = relationship(foreign_keys=[job_role_id])
    interview: Mapped[Optional["Interview"]] = relationship(back_populates="booking_tokens")


class ReschedulingHistory(Base):
    __tablename__ = "rescheduling_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    interview_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_slot_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interview_slots.id", ondelete="SET NULL"), nullable=True
    )
    new_slot_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interview_slots.id", ondelete="SET NULL"), nullable=True
    )
    previous_start_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    previous_end_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    new_start_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    new_end_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    changed_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_by_role: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    interview: Mapped["Interview"] = relationship(back_populates="rescheduling_history")
    changed_by_user: Mapped[Optional["User"]] = relationship(foreign_keys=[changed_by_user_id])
