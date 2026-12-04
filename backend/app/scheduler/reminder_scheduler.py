"""APScheduler background job for 24-hour interview reminder emails."""

from datetime import datetime, timedelta
import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import SessionLocal
from app.models import Interview, InterviewParticipant, InterviewStatus, Interviewer
from app.services.email_service import send_reminder_notifications
from app.utils.timezone import utc_now

logger = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None


def process_due_reminders(db: Session, now_utc: Optional[datetime] = None) -> int:
    """
    Find scheduled/rescheduled interviews starting within the next 24 hours
    and dispatch deduplicated 24-hour reminder emails.
    Returns the number of reminder notifications newly sent.
    """
    settings = get_settings()
    now = now_utc or utc_now()
    horizon = now + timedelta(hours=settings.REMINDER_LEAD_HOURS, minutes=2)

    interviews = (
        db.execute(
            select(Interview)
            .options(
                joinedload(Interview.candidate),
                joinedload(Interview.job_role),
                joinedload(Interview.primary_interviewer).joinedload(Interviewer.user),
                joinedload(Interview.participants)
                .joinedload(InterviewParticipant.interviewer)
                .joinedload(Interviewer.user),
            )
            .where(
                Interview.status.in_([InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED]),
                Interview.scheduled_start_utc > now,
                Interview.scheduled_start_utc <= horizon,
            )
        )
        .unique()
        .scalars()
        .all()
    )

    sent_count = 0
    for interview in interviews:
        notifications = send_reminder_notifications(db, interview)
        sent_count += len(notifications)
    return sent_count


def _reminder_job() -> None:
    db = SessionLocal()
    try:
        count = process_due_reminders(db)
        if count:
            logger.info("Dispatched %d 24-hour interview reminder emails", count)
    except Exception as exc:
        logger.exception("Error while running 24-hour reminder job: %s", exc)
    finally:
        db.close()


def start_scheduler() -> None:
    global _scheduler
    settings = get_settings()
    if not settings.ENABLE_SCHEDULER:
        return
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    _scheduler.add_job(
        _reminder_job,
        "interval",
        seconds=settings.REMINDER_CHECK_INTERVAL_SECONDS,
        id="interviewflow_24h_reminders",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info(
        "APScheduler started (reminder check every %ss)",
        settings.REMINDER_CHECK_INTERVAL_SECONDS,
    )


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
