"""Feedback ORM model with structured 1-5 ratings and independent submission tracking."""

from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import RecommendationType
from app.utils.timezone import utc_now


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (
        UniqueConstraint("interview_id", "interviewer_id", name="uq_feedback_interview_interviewer"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    interview_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    interviewer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("interviewers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    technical_knowledge: Mapped[int] = mapped_column(Integer, nullable=False)
    communication_skills: Mapped[int] = mapped_column(Integer, nullable=False)
    problem_solving_ability: Mapped[int] = mapped_column(Integer, nullable=False)
    team_cultural_fit: Mapped[int] = mapped_column(Integer, nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    recommendation: Mapped[RecommendationType] = mapped_column(
        Enum(
            RecommendationType,
            values_callable=lambda obj: [e.value for e in obj],
            native_enum=False,
        ),
        nullable=False,
    )
    comments: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at_utc: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    interview: Mapped["Interview"] = relationship(back_populates="feedbacks")
    interviewer: Mapped["Interviewer"] = relationship(back_populates="feedbacks")
