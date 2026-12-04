"""Domain enumerations for InterviewFlow."""

import enum


class UserRole(str, enum.Enum):
    RECRUITER = "recruiter"
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"
    HIRING_MANAGER = "hiring_manager"


class CandidateStage(str, enum.Enum):
    NEW = "new"
    INVITED = "invited"
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    ADVANCE = "advance"
    HOLD = "hold"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class AvailabilityType(str, enum.Enum):
    ONE_TIME = "one_time"
    RECURRING = "recurring"


class SlotStatus(str, enum.Enum):
    AVAILABLE = "available"
    BOOKED = "booked"
    BLOCKED = "blocked"


class InterviewStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    RESCHEDULED = "rescheduled"
    CANCELLED = "cancelled"


class InterviewType(str, enum.Enum):
    SCREENING = "screening"
    TECHNICAL = "technical"
    SYSTEM_DESIGN = "system_design"
    PANEL = "panel"
    BEHAVIORAL = "behavioral"
    FINAL = "final"


class RecommendationType(str, enum.Enum):
    ADVANCE = "advance"
    HOLD = "hold"
    REJECT = "reject"


class NotificationType(str, enum.Enum):
    BOOKING_CONFIRMATION = "booking_confirmation"
    CALENDAR_INVITE = "calendar_invite"
    RESCHEDULE_NOTICE = "reschedule_notice"
    CANCELLATION_NOTICE = "cancellation_notice"
    REMINDER_24H = "reminder_24h"


class NotificationStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
