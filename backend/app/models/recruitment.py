"""JobRole and Candidate ORM models."""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import CandidateStage
from app.utils.timezone import utc_now


class JobRole(Base):
    __tablename__ = "job_roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str] = mapped_column(String(120), nullable=False)
    level: Mapped[str] = mapped_column(String(80), default="Senior", nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    hiring_manager_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    hiring_manager: Mapped[Optional["User"]] = relationship()
    candidates: Mapped[list["Candidate"]] = relationship(back_populates="job_role")
    interviews: Mapped[list["Interview"]] = relationship(back_populates="job_role")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    job_role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_roles.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    recruiter_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recruiters.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assigned_interviewer_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    resume_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    stage: Mapped[CandidateStage] = mapped_column(
        Enum(CandidateStage, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        default=CandidateStage.NEW,
        nullable=False,
        index=True,
    )
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    user: Mapped[Optional["User"]] = relationship(back_populates="candidate_profile")
    job_role: Mapped["JobRole"] = relationship(back_populates="candidates")
    recruiter: Mapped["Recruiter"] = relationship(back_populates="candidates")
    assigned_interviewer: Mapped[Optional["Interviewer"]] = relationship(
        back_populates="assigned_candidates"
    )
    booking_tokens: Mapped[list["BookingToken"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )
    interviews: Mapped[list["Interview"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )
