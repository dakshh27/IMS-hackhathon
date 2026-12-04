"""Tests for .ics calendar invitations, email delivery records, and 24-hour reminder deduplication."""

from datetime import timedelta

from icalendar import Calendar
from sqlalchemy import select

from app.models import Notification, NotificationType
from app.scheduler.reminder_scheduler import process_due_reminders
from app.services.email_service import CAPTURED_EMAILS, clear_captured_emails
from app.utils.timezone import utc_now
from tests.conftest import login_as


def test_calendar_ics_and_email_lifecycle(client, db_session):
    ctx = client.get("/api/public/book/demo-book-meera-frontend").json()
    slot_1 = ctx["available_slots"][0]["slot_id"]
    slot_2 = ctx["available_slots"][1]["slot_id"]

    # 1. Confirm booking -> emails + .ics sent to candidate & interviewer
    book_res = client.post(
        "/api/public/book/demo-book-meera-frontend/confirm",
        json={"slot_id": slot_1},
    )
    assert book_res.status_code == 200
    iv = book_res.json()

    # Verify emails captured for both Meera and Priya
    recipients = {e["to"] for e in CAPTURED_EMAILS}
    assert "meera.krishnan@candidates.interviewflow.dev" in recipients
    assert "priya.iyer@interviewflow.dev" in recipients
    assert all(e["ics"] is not None for e in CAPTURED_EMAILS)

    # Download and parse .ics directly via public endpoint
    ics_resp = client.get("/api/public/book/demo-book-meera-frontend/ics")
    assert ics_resp.status_code == 200
    cal = Calendar.from_ical(ics_resp.content)
    assert str(cal.get("METHOD")) == "REQUEST"
    events = [c for c in cal.walk() if c.name == "VEVENT"]
    assert len(events) == 1
    ev = events[0]
    assert str(ev.get("UID")) == iv["uid"]
    assert int(ev.get("SEQUENCE")) == 0
    assert str(ev.get("STATUS")) == "CONFIRMED"
    desc = str(ev.get("DESCRIPTION"))
    assert "Meera Krishnan" in desc
    assert "Priya Iyer" in desc
    assert iv["meeting_link"] in desc

    # 2. Reschedule -> stable UID, SEQUENCE == 1, updated email sent
    clear_captured_emails()
    resch_res = client.post(
        "/api/public/book/demo-book-meera-frontend/reschedule",
        json={"new_slot_id": slot_2, "reason": "Time change"},
    )
    assert resch_res.status_code == 200
    assert len(CAPTURED_EMAILS) == 2

    ics_resch = client.get("/api/public/book/demo-book-meera-frontend/ics")
    cal2 = Calendar.from_ical(ics_resch.content)
    ev2 = [c for c in cal2.walk() if c.name == "VEVENT"][0]
    assert str(ev2.get("UID")) == iv["uid"]
    assert int(ev2.get("SEQUENCE")) == 1

    # 3. Cancel -> METHOD:CANCEL, STATUS:CANCELLED, SEQUENCE == 2
    clear_captured_emails()
    cancel_res = client.post(
        "/api/public/book/demo-book-meera-frontend/cancel",
        json={"reason": "No longer available"},
    )
    assert cancel_res.status_code == 200
    assert len(CAPTURED_EMAILS) == 2
    assert all(e["ics_method"] == "CANCEL" for e in CAPTURED_EMAILS)

    ics_cancel = client.get("/api/public/book/demo-book-meera-frontend/ics")
    cal3 = Calendar.from_ical(ics_cancel.content)
    assert str(cal3.get("METHOD")) == "CANCEL"
    ev3 = [c for c in cal3.walk() if c.name == "VEVENT"][0]
    assert str(ev3.get("UID")) == iv["uid"]
    assert int(ev3.get("SEQUENCE")) == 2
    assert str(ev3.get("STATUS")) == "CANCELLED"


def test_24h_reminder_scheduling_and_deduplication(client, db_session):
    clear_captured_emails()
    # Seeded Aarav Patel interview is scheduled at now + 18 hours (inside 24h reminder window)
    sent_first = process_due_reminders(db_session, now_utc=utc_now())
    assert sent_first >= 2  # Candidate + Interviewer

    reminder_emails = [e for e in CAPTURED_EMAILS if "Reminder (24h)" in e["subject"]]
    assert len(reminder_emails) >= 2

    # Running reminder job again immediately must send ZERO duplicates!
    clear_captured_emails()
    sent_second = process_due_reminders(db_session, now_utc=utc_now())
    assert sent_second == 0
    assert len(CAPTURED_EMAILS) == 0

    # Verify DB notification records exist
    notifs = (
        db_session.execute(
            select(Notification).where(
                Notification.notification_type == NotificationType.REMINDER_24H
            )
        )
        .scalars()
        .all()
    )
    assert len(notifs) == sent_first

    # Also verify recruiter trigger endpoint works without sending duplicates
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    trig = client.post("/api/notifications/run-reminders", headers=rec_headers)
    assert trig.status_code == 200
    assert trig.json()["reminders_sent"] == 0

    # Verify built-in inbox endpoint returns persisted HTML emails
    inbox = client.get("/api/notifications/inbox", headers=rec_headers)
    assert inbox.status_code == 200
    msgs = inbox.json()["messages"]
    assert len(msgs) >= sent_first
    assert all(m["body_html"] for m in msgs)

    # Verify SMTP config read and test email endpoint
    smtp_cfg = client.get("/api/notifications/smtp-config", headers=rec_headers)
    assert smtp_cfg.status_code == 200
    assert "smtp_host" in smtp_cfg.json()

    test_mail = client.post(
        "/api/notifications/test-smtp",
        headers=rec_headers,
        json={"recipient_email": "verify.smtp@candidates.interviewflow.dev"},
    )
    assert test_mail.status_code == 200
    assert test_mail.json()["status"] == "sent"
