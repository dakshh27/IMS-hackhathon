"""Recruitment status dashboard, analytics, Excel export, and notification endpoints."""

from datetime import date
import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings, reload_settings
from app.database import get_db
from app.models import InterviewStatus, Notification, NotificationType, User, UserRole
from app.scheduler.reminder_scheduler import process_due_reminders
from app.schemas.dashboard import (
    CandidateComparisonRowOut,
    DashboardOverviewOut,
    InterviewerWorkloadOut,
)
from app.security.dependencies import get_current_user, require_roles
from app.services.dashboard_service import (
    get_candidate_comparison,
    get_dashboard_overview,
    get_interviewer_workload,
)
from app.services.email_service import _record_and_send
from app.services.export_service import generate_interviews_excel
from app.utils.timezone import format_ist_iso

router = APIRouter(prefix="/api", tags=["Dashboard & Analytics"])


@router.get("/dashboard/overview", response_model=DashboardOverviewOut)
def dashboard_overview(
    recruiter_id: Optional[int] = Query(default=None),
    job_role_id: Optional[int] = Query(default=None),
    status_filter: Optional[InterviewStatus] = Query(default=None, alias="status"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    return get_dashboard_overview(
        db=db,
        recruiter_id=recruiter_id,
        job_role_id=job_role_id,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/dashboard/workload", response_model=list[InterviewerWorkloadOut])
def dashboard_workload(
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    return get_interviewer_workload(db)


@router.get("/dashboard/candidate-comparison", response_model=list[CandidateComparisonRowOut])
def dashboard_candidate_comparison(
    job_role_id: Optional[int] = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    return get_candidate_comparison(db, job_role_id=job_role_id)


@router.get("/dashboard/export.xlsx")
def export_dashboard_excel(
    recruiter_id: Optional[int] = Query(default=None),
    job_role_id: Optional[int] = Query(default=None),
    status_filter: Optional[InterviewStatus] = Query(default=None, alias="status"),
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    xlsx_bytes = generate_interviews_excel(
        db=db,
        recruiter_id=recruiter_id,
        job_role_id=job_role_id,
        status_filter=status_filter,
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="interviewflow_report.xlsx"',
        },
    )


def _serialize_notification(n: Notification) -> dict:
    return {
        "id": n.id,
        "interview_id": n.interview_id,
        "recipient_email": n.recipient_email,
        "recipient_role": n.recipient_role,
        "notification_type": n.notification_type.value,
        "subject": n.subject,
        "body_preview": n.body_preview,
        "body_html": n.body_html,
        "has_ics_attachment": n.has_ics_attachment,
        "status": n.status.value,
        "error_message": n.error_message,
        "sent_at_ist": format_ist_iso(n.sent_at_utc),
        "created_at_ist": format_ist_iso(n.created_at),
    }


@router.get("/notifications")
def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    rows = (
        db.execute(
            select(Notification).order_by(Notification.created_at.desc()).limit(limit)
        )
        .scalars()
        .all()
    )
    return [_serialize_notification(n) for n in rows]


@router.get("/notifications/inbox")
def my_email_inbox(
    limit: int = Query(default=100, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Built-in web inbox: Recruiters/HMs see all dispatched emails; Interviewers/Candidates see their own."""
    stmt = select(Notification).order_by(Notification.created_at.desc()).limit(limit)
    if current_user.role in {UserRole.CANDIDATE, UserRole.INTERVIEWER}:
        stmt = (
            select(Notification)
            .where(Notification.recipient_email == current_user.email)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
    rows = db.execute(stmt).scalars().all()
    settings = get_settings()
    return {
        "smtp_mode": "dry_run_local_inbox" if settings.EMAIL_DRY_RUN else f"smtp://{settings.SMTP_HOST}:{settings.SMTP_PORT}",
        "smtp_host": settings.SMTP_HOST,
        "smtp_port": settings.SMTP_PORT,
        "email_dry_run": settings.EMAIL_DRY_RUN,
        "messages": [_serialize_notification(n) for n in rows],
    }


class TestEmailRequest(BaseModel):
    recipient_email: EmailStr


class SmtpConfigOut(BaseModel):
    email_dry_run: bool
    smtp_host: str
    smtp_port: int
    smtp_use_tls: bool
    smtp_use_ssl: bool
    smtp_username: Optional[str] = None
    smtp_from_email: str
    smtp_from_name: str
    has_smtp_password: bool


class SmtpConfigUpdate(BaseModel):
    email_dry_run: bool = False
    smtp_host: str = Field(min_length=1, max_length=255)
    smtp_port: int = Field(ge=1, le=65535)
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: EmailStr
    smtp_from_name: str = Field(default="InterviewFlow Scheduling", min_length=1, max_length=120)


def _persist_env_updates(updates: dict[str, str]) -> None:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    existing_keys: dict[str, int] = {}
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            existing_keys[k] = idx

    for k, v in updates.items():
        clean_v = str(v).replace("\r", "").replace("\n", "")
        entry = f"{k}={clean_v}"
        if k in existing_keys:
            lines[existing_keys[k]] = entry
        else:
            lines.append(entry)
        os.environ[k] = clean_v

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@router.get("/notifications/smtp-config", response_model=SmtpConfigOut)
def get_smtp_config(
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
):
    s = get_settings()
    return SmtpConfigOut(
        email_dry_run=s.EMAIL_DRY_RUN,
        smtp_host=s.SMTP_HOST,
        smtp_port=s.SMTP_PORT,
        smtp_use_tls=s.SMTP_USE_TLS,
        smtp_use_ssl=s.SMTP_USE_SSL,
        smtp_username=s.SMTP_USERNAME,
        smtp_from_email=s.SMTP_FROM_EMAIL,
        smtp_from_name=s.SMTP_FROM_NAME,
        has_smtp_password=bool(s.SMTP_PASSWORD),
    )


@router.put("/notifications/smtp-config", response_model=SmtpConfigOut)
def update_smtp_config(
    payload: SmtpConfigUpdate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
):
    current = get_settings()
    password_to_save = (
        payload.smtp_password
        if payload.smtp_password is not None and payload.smtp_password != ""
        else (current.SMTP_PASSWORD or "")
    )
    if payload.smtp_host.strip().lower() == "smtp.gmail.com" and password_to_save:
        password_to_save = password_to_save.replace(" ", "")
    updates = {
        "EMAIL_DRY_RUN": "true" if payload.email_dry_run else "false",
        "SMTP_HOST": payload.smtp_host.strip(),
        "SMTP_PORT": str(payload.smtp_port),
        "SMTP_USE_TLS": "true" if payload.smtp_use_tls else "false",
        "SMTP_USE_SSL": "true" if payload.smtp_use_ssl else "false",
        "SMTP_USERNAME": (payload.smtp_username or "").strip(),
        "SMTP_PASSWORD": password_to_save,
        "SMTP_FROM_EMAIL": str(payload.smtp_from_email).strip(),
        "SMTP_FROM_NAME": payload.smtp_from_name.strip(),
    }
    _persist_env_updates(updates)
    s = reload_settings()
    return SmtpConfigOut(
        email_dry_run=s.EMAIL_DRY_RUN,
        smtp_host=s.SMTP_HOST,
        smtp_port=s.SMTP_PORT,
        smtp_use_tls=s.SMTP_USE_TLS,
        smtp_use_ssl=s.SMTP_USE_SSL,
        smtp_username=s.SMTP_USERNAME,
        smtp_from_email=s.SMTP_FROM_EMAIL,
        smtp_from_name=s.SMTP_FROM_NAME,
        has_smtp_password=bool(s.SMTP_PASSWORD),
    )


@router.post("/notifications/test-smtp")
def send_test_smtp_email(
    payload: TestEmailRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    notif = _record_and_send(
        db=db,
        interview_id=None,
        recipient_email=str(payload.recipient_email),
        recipient_role="test",
        notification_type=NotificationType.BOOKING_CONFIRMATION,
        subject="InterviewFlow SMTP Test Email",
        text_body="This is a test email from InterviewFlow confirming your notification pipeline works.",
        html_body="<p>This is a <strong>test email</strong> from InterviewFlow confirming your notification pipeline works.</p>",
    )
    return _serialize_notification(notif)


@router.post("/notifications/run-reminders")
def trigger_reminders_now(
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    count = process_due_reminders(db)
    return {"reminders_sent": count}
