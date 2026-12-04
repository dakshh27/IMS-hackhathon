"""User, Recruiter, and Interviewer ORM models."""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import UserRole
from app.utils.timezone import utc_now


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, values_callable=lambda obj: [e.value for e in obj], native_enum=False),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    recruiter_profile: Mapped[Optional["Recruiter"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    interviewer_profile: Mapped[Optional["Interviewer"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    candidate_profile: Mapped[Optional["Candidate"]] = relationship(
        back_populates="user", uselist=False
    )


class Recruiter(Base):
    __tablename__ = "recruiters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    department: Mapped[str] = mapped_column(String(120), default="Talent Acquisition", nullable=False)
    title: Mapped[str] = mapped_column(String(120), default="Technical Recruiter", nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="recruiter_profile")
    candidates: Mapped[list["Candidate"]] = relationship(back_populates="recruiter")
    interviews: Mapped[list["Interview"]] = relationship(back_populates="recruiter")


class Interviewer(Base):
    __tablename__ = "interviewers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    department: Mapped[str] = mapped_column(String(120), default="Engineering", nullable=False)
    title: Mapped[str] = mapped_column(String(120), default="Senior Engineer", nullable=False)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    meeting_link: Mapped[str] = mapped_column(
        String(500), default="https://meet.interviewflow.local/room", nullable=False
    )
    default_duration_minutes: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    is_accepting_interviews: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="interviewer_profile")
    availabilities: Mapped[list["Availability"]] = relationship(
        back_populates="interviewer", cascade="all, delete-orphan"
    )
    slots: Mapped[list["InterviewSlot"]] = relationship(
        back_populates="interviewer", cascade="all, delete-orphan"
    )
    assigned_candidates: Mapped[list["Candidate"]] = relationship(
        back_populates="assigned_interviewer"
    )
    participations: Mapped[list["InterviewParticipant"]] = relationship(
        back_populates="interviewer"
    )
    feedbacks: Mapped[list["Feedback"]] = relationship(back_populates="interviewer")
