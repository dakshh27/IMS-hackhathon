# InterviewFlow Architecture & Engineering Notes

## 1. System Overview

InterviewFlow is a full-stack interview scheduling and evaluation platform built with:

- **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2.0 ORM, Alembic migrations, PyJWT, bcrypt, `icalendar`, APScheduler, OpenPyXL.
- **Database:** MySQL 8 (`utf8mb4`), normalized across 13 tables with foreign keys, unique constraints, and indexes.
- **Email & Calendar Testing:** Mailpit SMTP (`1025`) and Web Inbox (`8025`) with RFC 5545 `.ics` attachments.
- **Frontend:** Responsive HTML5, CSS3, and Vanilla JavaScript served directly by FastAPI, featuring four dedicated role dashboards and a token-scoped candidate self-service booking page.

## 2. Double-Booking Prevention (Concurrency Control)

Concurrent booking requests are serialized and protected across three layers in `backend/app/services/booking_service.py`:

1. **Pessimistic Row-Level Locking (`SELECT ... FOR UPDATE`):**
   - Locks the `booking_tokens` row, target `interview_slots` row, and participating `interviewers` rows (ordered by ascending `interviewer.id` to prevent deadlocks).
2. **Backend Availability & Overlap Revalidation:**
   - Re-checks active `scheduled`/`rescheduled` interviews across all primary and panel participants before claiming the slot.
3. **Atomic Conditional Claim & Database Unique Constraint:**
   - Performs an atomic `UPDATE interview_slots SET status='booked', version=version+1 WHERE id=:id AND status='available'` and verifies `rowcount == 1`.
   - Enforces `uq_interview_active_slot` (`UNIQUE(slot_id, active_lock_key)`) on `interviews` (`active_lock_key = 1` while active, `NULL` when cancelled/completed), rolling back immediately with HTTP `409 Conflict` on any race condition.

## 3. Independent Feedback Protection

Enforced strictly in `backend/app/services/feedback_service.py` on `GET /api/interviews/{id}/feedback`:

- **Candidates:** Always receive `403 Forbidden`.
- **Interviewers:** Must be assigned participants (`403 Forbidden` otherwise). Before returning peer evaluations, the backend checks whether a `Feedback` record exists for `(interview_id, viewer_interviewer_id)`. If not, `can_view_peer_feedback` is `false`, `feedbacks` is `[]`, and `aggregate_average` is `null`. Once the interviewer submits their own evaluation, peer feedback unlocks immediately.
- **Recruiters & Hiring Managers:** Authorized to review all submitted evaluations at any time.

## 4. Timezone & Calendar Invitations

- All database `DATETIME` timestamps are stored in naive **UTC**.
- Availability rules and API/UI displays operate in **`Asia/Kolkata` (IST, +05:30)**.
- `backend/app/services/calendar_service.py` generates RFC 5545 `.ics` invitations using a stable `UID` (`interview-{uuid}@interviewflow.local`) and increments `SEQUENCE` on every reschedule (`METHOD:REQUEST`) and cancellation (`METHOD:CANCEL`, `STATUS:CANCELLED`).

## 5. Automated 24-Hour Reminders

- APScheduler runs `process_due_reminders` every 60 seconds (`REMINDER_CHECK_INTERVAL_SECONDS`), identifying active interviews within the next 24 hours.
- Duplicate emails are prevented at the database level via `notifications.dedup_key` (`reminder_24h:{interview_id}:{recipient_email}:seq{ics_sequence}`).
