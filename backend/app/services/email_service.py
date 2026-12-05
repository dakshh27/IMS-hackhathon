"""Email notification, real SMTP/TLS, and Mailpit delivery service."""

from email.message import EmailMessage
import logging
import smtplib
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    BookingToken,
    Interview,
    Notification,
    NotificationStatus,
    NotificationType,
)
from app.services.calendar_service import build_interview_ics
from app.utils.timezone import format_ist_human, utc_now, utc_to_ist

logger = logging.getLogger(__name__)

# Used in automated tests when EMAIL_DRY_RUN=True
CAPTURED_EMAILS: list[dict] = []


def clear_captured_emails() -> None:
    CAPTURED_EMAILS.clear()


def _send_smtp_message(
    recipient_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    ics_bytes: bytes | None = None,
    ics_method: str = "REQUEST",
) -> tuple[bool, Optional[str]]:
    settings = get_settings()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>"
    msg["To"] = recipient_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    if ics_bytes is not None:
        msg.add_attachment(
            ics_bytes,
            maintype="text",
            subtype="calendar",
            filename="interview_invite.ics",
            params={"method": ics_method, "charset": "UTF-8"},
        )

    if settings.EMAIL_DRY_RUN:
        CAPTURED_EMAILS.append(
            {
                "to": recipient_email,
                "subject": subject,
                "text": text_body,
                "html": html_body,
                "ics": ics_bytes.decode("utf-8", errors="ignore") if ics_bytes else None,
                "ics_method": ics_method if ics_bytes else None,
            }
        )
        return True, None

    try:
        if settings.SMTP_USE_SSL:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                if settings.SMTP_USE_TLS:
                    server.starttls()
                if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
        return True, None
    except Exception as exc:
        logger.warning("SMTP delivery to %s failed: %s", recipient_email, exc)
        return False, str(exc)


def _record_and_send(
    db: Session,
    interview_id: Optional[int],
    recipient_email: str,
    recipient_role: str,
    notification_type: NotificationType,
    subject: str,
    text_body: str,
    html_body: str,
    ics_bytes: bytes | None = None,
    ics_method: str = "REQUEST",
    dedup_key: Optional[str] = None,
) -> Optional[Notification]:
    if dedup_key:
        existing = db.execute(
            select(Notification).where(Notification.dedup_key == dedup_key)
        ).scalar_one_or_none()
        if existing:
            return None

    notif = Notification(
        interview_id=interview_id,
        recipient_email=recipient_email,
        recipient_role=recipient_role,
        notification_type=notification_type,
        subject=subject,
        body_preview=text_body[:1500],
        body_html=html_body,
        has_ics_attachment=ics_bytes is not None,
        status=NotificationStatus.PENDING,
        dedup_key=dedup_key,
    )
    db.add(notif)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return None

    ok, err = _send_smtp_message(
        recipient_email=recipient_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        ics_bytes=ics_bytes,
        ics_method=ics_method,
    )
    notif.status = NotificationStatus.SENT if ok else NotificationStatus.FAILED
    notif.error_message = err
    notif.sent_at_utc = utc_now() if ok else None
    db.commit()
    db.refresh(notif)
    return notif


def _get_interview_recipients(interview: Interview) -> list[tuple[str, str, str]]:
    """Return list of (name, email, role) for candidate and all participating interviewers."""
    recipients: list[tuple[str, str, str]] = []
    if interview.candidate:
        recipients.append((interview.candidate.full_name, interview.candidate.email, "candidate"))

    seen_emails = {interview.candidate.email} if interview.candidate else set()
    if interview.participants:
        for part in interview.participants:
            if part.interviewer and part.interviewer.user:
                email = part.interviewer.user.email
                if email not in seen_emails:
                    recipients.append((part.interviewer.user.full_name, email, "interviewer"))
                    seen_emails.add(email)
    elif interview.primary_interviewer and interview.primary_interviewer.user:
        email = interview.primary_interviewer.user.email
        if email not in seen_emails:
            recipients.append(
                (interview.primary_interviewer.user.full_name, email, "interviewer")
            )
    return recipients


def send_booking_invitation_email(db: Session, booking_token: BookingToken) -> Optional[Notification]:
    """Send self-service booking link invitation email to candidate when token is generated."""
    if not booking_token.candidate:
        return None
    settings = get_settings()
    booking_url = f"{settings.BASE_URL.rstrip('/')}/book/{booking_token.token}"
    candidate_name = booking_token.candidate.full_name
    role_title = booking_token.job_role.title if booking_token.job_role else "Interview"
    interviewer_name = (
        booking_token.interviewer.user.full_name
        if booking_token.interviewer and booking_token.interviewer.user
        else "Interviewer"
    )
    expires_ist = format_ist_human(booking_token.expires_at_utc) or ""

    subject = f"Schedule Your Interview: {role_title} at InterviewFlow"
    text_body = (
        f"Hi {candidate_name},\n\n"
        f"You have been invited to schedule your {booking_token.interview_type.value.replace('_', ' ')} interview for {role_title}.\n\n"
        f"Interviewer: {interviewer_name}\n"
        f"Duration: {booking_token.duration_minutes} minutes\n"
        f"Book your slot here: {booking_url}\n"
        f"Link expires: {expires_ist}\n"
    )
    html_body = f"""
    <div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;">
      <div style="background:#ffffff;padding:24px;border-radius:10px;border:1px solid #e2e8f0;">
        <h2 style="color:#4f46e5;margin-top:0;">Schedule Your Interview</h2>
        <p>Hi <strong>{candidate_name}</strong>,</p>
        <p>You have been invited to choose a convenient interview slot for <strong>{role_title}</strong>.</p>
        <p><strong>Interviewer:</strong> {interviewer_name}<br/>
           <strong>Duration:</strong> {booking_token.duration_minutes} minutes<br/>
           <strong>Expires:</strong> {expires_ist}</p>
        <p style="margin:20px 0;">
          <a href="{booking_url}" style="background:#4f46e5;color:#ffffff;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600;display:inline-block;">
            Choose Your Interview Slot
          </a>
        </p>
        <p style="color:#64748b;font-size:12px;">Direct link: <a href="{booking_url}">{booking_url}</a></p>
      </div>
    </div>
    """
    return _record_and_send(
        db=db,
        interview_id=None,
        recipient_email=booking_token.candidate.email,
        recipient_role="candidate",
        notification_type=NotificationType.BOOKING_CONFIRMATION,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


def send_booking_notifications(db: Session, interview: Interview) -> list[Notification]:
    """Send booking confirmation + .ics calendar invite to candidate and all interviewers."""
    ics_bytes = build_interview_ics(interview, method="REQUEST")
    start_ist_dt = utc_to_ist(interview.scheduled_start_utc)
    date_label_ist = start_ist_dt.strftime("%d %b %Y (%A)") if start_ist_dt else ""
    start_ist = format_ist_human(interview.scheduled_start_utc)
    end_ist = format_ist_human(interview.scheduled_end_utc)
    role_title = interview.job_role.title if interview.job_role else "Role"
    candidate_name = interview.candidate.full_name if interview.candidate else "Candidate"
    candidate_email = interview.candidate.email if interview.candidate else ""
    status_label = interview.status.value.replace("_", " ").title()
    interviewer_details = ", ".join(
        f"{p.interviewer.user.full_name} ({p.interviewer.title})"
        for p in (interview.participants or [])
        if p.interviewer and p.interviewer.user
    ) or (
        f"{interview.primary_interviewer.user.full_name} ({interview.primary_interviewer.title})"
        if interview.primary_interviewer and interview.primary_interviewer.user
        else "Interviewer"
    )

    sent: list[Notification] = []
    for name, email, role in _get_interview_recipients(interview):
        subject = f"Interview Confirmed: {candidate_name} — {role_title} ({start_ist})"
        text_body = (
            f"Hi {name},\n\n"
            f"Your interview on InterviewFlow has been confirmed.\n\n"
            f"Status: {status_label}\n"
            f"Candidate: {candidate_name} ({candidate_email})\n"
            f"Role: {role_title}\n"
            f"Interviewer(s): {interviewer_details}\n"
            f"Date: {date_label_ist}\n"
            f"Start Time: {start_ist}\n"
            f"End Time: {end_ist}\n"
            f"Duration: {interview.duration_minutes} minutes\n"
            f"Meeting Link: {interview.meeting_link}\n"
            f"Location: {interview.location}\n\n"
            f"A calendar invitation (.ics) is attached to this email.\n"
        )
        html_body = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;">
          <div style="background:#ffffff;padding:24px;border-radius:10px;border:1px solid #e2e8f0;">
            <h2 style="color:#4f46e5;margin-top:0;">Interview Confirmed</h2>
            <p>Hi <strong>{name}</strong>,</p>
            <p>Your interview has been scheduled via <strong>InterviewFlow</strong>.</p>
            <table style="width:100%;border-collapse:collapse;margin:16px 0;">
              <tr><td style="padding:6px 0;color:#64748b;">Status</td><td style="padding:6px 0;font-weight:700;color:#059669;">{status_label}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Candidate</td><td style="padding:6px 0;font-weight:600;">{candidate_name} ({candidate_email})</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Role</td><td style="padding:6px 0;font-weight:600;">{role_title}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Interviewer(s)</td><td style="padding:6px 0;">{interviewer_details}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Date</td><td style="padding:6px 0;font-weight:600;">{date_label_ist}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Time (IST)</td><td style="padding:6px 0;font-weight:600;">{start_ist} &ndash; {end_ist}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Duration</td><td style="padding:6px 0;">{interview.duration_minutes} minutes</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Meeting Link</td><td style="padding:6px 0;"><a href="{interview.meeting_link}">{interview.meeting_link}</a></td></tr>
            </table>
            <p style="color:#475569;font-size:13px;">The <code>.ics</code> calendar invitation is attached to update your calendar.</p>
          </div>
        </div>
        """
        notif = _record_and_send(
            db=db,
            interview_id=interview.id,
            recipient_email=email,
            recipient_role=role,
            notification_type=NotificationType.BOOKING_CONFIRMATION,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=ics_bytes,
            ics_method="REQUEST",
        )
        if notif:
            sent.append(notif)
    return sent


def send_reschedule_notifications(
    db: Session,
    interview: Interview,
    old_start_ist: str,
    old_end_ist: str | None = None,
    reason: str | None = None,
) -> list[Notification]:
    """Send updated calendar invite and detailed reschedule notification to candidate and all interviewers."""
    ics_bytes = build_interview_ics(interview, method="REQUEST")
    new_start_ist = format_ist_human(interview.scheduled_start_utc)
    new_end_ist = format_ist_human(interview.scheduled_end_utc)
    new_start_dt = utc_to_ist(interview.scheduled_start_utc)
    new_date_label = new_start_dt.strftime("%d %b %Y (%A)") if new_start_dt else ""
    role_title = interview.job_role.title if interview.job_role else "Role"
    candidate_name = interview.candidate.full_name if interview.candidate else "Candidate"
    candidate_email = interview.candidate.email if interview.candidate else ""
    status_label = interview.status.value.replace("_", " ").title()
    previous_window = f"{old_start_ist} – {old_end_ist}" if old_end_ist else old_start_ist
    reason_text = (
        reason
        or (interview.rescheduling_history[-1].reason if interview.rescheduling_history else None)
        or "Interviewer availability conflict"
    )
    interviewer_details = ", ".join(
        f"{p.interviewer.user.full_name} ({p.interviewer.title})"
        for p in (interview.participants or [])
        if p.interviewer and p.interviewer.user
    ) or (
        f"{interview.primary_interviewer.user.full_name} ({interview.primary_interviewer.title})"
        if interview.primary_interviewer and interview.primary_interviewer.user
        else "Interviewer"
    )

    sent: list[Notification] = []
    for name, email, role in _get_interview_recipients(interview):
        subject = f"Interview Rescheduled (Time Changed): {candidate_name} — {role_title} ({new_start_ist})"
        text_body = (
            f"Hi {name},\n\n"
            f"Please note that your interview time on InterviewFlow has changed and been rescheduled.\n\n"
            f"Updated Status: {status_label}\n"
            f"Candidate: {candidate_name} ({candidate_email})\n"
            f"Role: {role_title}\n"
            f"Interviewer(s): {interviewer_details}\n"
            f"Previous Date & Time: {previous_window}\n"
            f"New Date: {new_date_label}\n"
            f"New Time: {new_start_ist} – {new_end_ist}\n"
            f"Duration: {interview.duration_minutes} minutes\n"
            f"Reason: {reason_text}\n"
            f"Meeting Link: {interview.meeting_link}\n\n"
            f"An updated calendar invitation (.ics, UID {interview.uid}, Sequence #{interview.ics_sequence}) is attached and replaces the previous event.\n"
        )
        html_body = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;">
          <div style="background:#ffffff;padding:24px;border-radius:10px;border:1px solid #e2e8f0;">
            <h2 style="color:#d97706;margin-top:0;">Interview Rescheduled &mdash; Time Changed</h2>
            <p>Hi <strong>{name}</strong>,</p>
            <p>Please note that the interview for <strong>{candidate_name}</strong> ({candidate_email}) &mdash; <strong>{role_title}</strong> has been moved to a new time slot.</p>
            <table style="width:100%;border-collapse:collapse;margin:16px 0;">
              <tr><td style="padding:6px 0;color:#64748b;">Updated Status</td><td style="padding:6px 0;font-weight:700;color:#d97706;">{status_label}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Interviewer(s)</td><td style="padding:6px 0;">{interviewer_details}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Previous Date &amp; Time</td><td style="padding:6px 0;text-decoration:line-through;color:#991b1b;">{previous_window}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">New Date</td><td style="padding:6px 0;font-weight:600;">{new_date_label}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">New Time (IST)</td><td style="padding:6px 0;font-weight:700;color:#059669;">{new_start_ist} &ndash; {new_end_ist}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Duration</td><td style="padding:6px 0;">{interview.duration_minutes} minutes</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Reason</td><td style="padding:6px 0;">{reason_text}</td></tr>
              <tr><td style="padding:6px 0;color:#64748b;">Meeting Link</td><td style="padding:6px 0;"><a href="{interview.meeting_link}">{interview.meeting_link}</a></td></tr>
            </table>
            <p style="color:#475569;font-size:13px;">The updated <code>.ics</code> invite is attached (Sequence #{interview.ics_sequence}) so your calendar updates the existing event cleanly.</p>
          </div>
        </div>
        """
        notif = _record_and_send(
            db=db,
            interview_id=interview.id,
            recipient_email=email,
            recipient_role=role,
            notification_type=NotificationType.RESCHEDULE_NOTICE,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=ics_bytes,
            ics_method="REQUEST",
        )
        if notif:
            sent.append(notif)
    return sent


def send_cancellation_notifications(db: Session, interview: Interview) -> list[Notification]:
    """Send cancellation email + METHOD:CANCEL .ics event."""
    ics_bytes = build_interview_ics(interview, method="CANCEL")
    start_ist = format_ist_human(interview.scheduled_start_utc)
    role_title = interview.job_role.title if interview.job_role else "Role"
    candidate_name = interview.candidate.full_name if interview.candidate else "Candidate"
    reason = interview.cancelled_reason or "Cancelled"

    sent: list[Notification] = []
    for name, email, role in _get_interview_recipients(interview):
        subject = f"Interview Cancelled: {candidate_name} — {role_title} ({start_ist})"
        text_body = (
            f"Hi {name},\n\n"
            f"The interview scheduled for {start_ist} has been cancelled.\n"
            f"Reason: {reason}\n\n"
            f"A calendar cancellation (.ics) is attached to remove this event from your calendar.\n"
        )
        html_body = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;">
          <div style="background:#ffffff;padding:24px;border-radius:10px;border:1px solid #e2e8f0;">
            <h2 style="color:#dc2626;margin-top:0;">Interview Cancelled</h2>
            <p>Hi <strong>{name}</strong>,</p>
            <p>The interview for <strong>{candidate_name}</strong> ({role_title}) originally at <strong>{start_ist}</strong> has been cancelled.</p>
            <p><strong>Reason:</strong> {reason}</p>
          </div>
        </div>
        """
        notif = _record_and_send(
            db=db,
            interview_id=interview.id,
            recipient_email=email,
            recipient_role=role,
            notification_type=NotificationType.CANCELLATION_NOTICE,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            ics_bytes=ics_bytes,
            ics_method="CANCEL",
        )
        if notif:
            sent.append(notif)
    return sent


def send_reminder_notifications(db: Session, interview: Interview) -> list[Notification]:
    """Send 24-hour reminder email, strictly deduplicated per (interview, recipient, sequence)."""
    start_ist = format_ist_human(interview.scheduled_start_utc)
    role_title = interview.job_role.title if interview.job_role else "Role"
    candidate_name = interview.candidate.full_name if interview.candidate else "Candidate"

    sent: list[Notification] = []
    for name, email, role in _get_interview_recipients(interview):
        dedup_key = f"reminder_24h:{interview.id}:{email}:seq{interview.ics_sequence}"
        subject = f"Reminder (24h): Interview with {candidate_name} — {role_title}"
        text_body = (
            f"Hi {name},\n\n"
            f"This is a friendly reminder that your interview is coming up in ~24 hours.\n\n"
            f"Candidate: {candidate_name}\n"
            f"Role: {role_title}\n"
            f"Time: {start_ist}\n"
            f"Duration: {interview.duration_minutes} minutes\n"
            f"Meeting Link: {interview.meeting_link}\n"
        )
        html_body = f"""
        <div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;">
          <div style="background:#ffffff;padding:24px;border-radius:10px;border:1px solid #e2e8f0;">
            <h2 style="color:#4f46e5;margin-top:0;">Upcoming Interview Reminder (24h)</h2>
            <p>Hi <strong>{name}</strong>,</p>
            <p>Your interview for <strong>{candidate_name}</strong> ({role_title}) is scheduled for <strong>{start_ist}</strong>.</p>
            <p><strong>Meeting Link:</strong> <a href="{interview.meeting_link}">{interview.meeting_link}</a></p>
          </div>
        </div>
        """
        notif = _record_and_send(
            db=db,
            interview_id=interview.id,
            recipient_email=email,
            recipient_role=role,
            notification_type=NotificationType.REMINDER_24H,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            dedup_key=dedup_key,
        )
        if notif:
            sent.append(notif)
    return sent
