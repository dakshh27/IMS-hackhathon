"""Export all ORM models for SQLAlchemy and Alembic discovery."""

from app.database import Base
from app.models.enums import (
    AvailabilityType,
    CandidateStage,
    InterviewStatus,
    InterviewType,
    NotificationStatus,
    NotificationType,
    RecommendationType,
    SlotStatus,
    UserRole,
)
from app.models.feedback import Feedback
from app.models.notification import Notification
from app.models.recruitment import Candidate, JobRole
from app.models.scheduling import (
    Availability,
    BookingToken,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    ReschedulingHistory,
)
from app.models.user import Interviewer, Recruiter, User

__all__ = [
    "Base",
    "UserRole",
    "CandidateStage",
    "AvailabilityType",
    "SlotStatus",
    "InterviewStatus",
    "InterviewType",
    "RecommendationType",
    "NotificationType",
    "NotificationStatus",
    "User",
    "Recruiter",
    "Interviewer",
    "JobRole",
    "Candidate",
    "Availability",
    "InterviewSlot",
    "Interview",
    "InterviewParticipant",
    "BookingToken",
    "ReschedulingHistory",
    "Feedback",
    "Notification",
]
