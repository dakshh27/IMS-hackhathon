# InterviewFlow

**InterviewFlow** is a full-stack Interview Scheduling, Self-Service Booking, Calendar Invitation, and Independent Feedback Management Platform built with **FastAPI, SQLAlchemy, Alembic, MySQL 8, Mailpit, APScheduler, OpenPyXL**, and **HTML5/CSS3/Vanilla JavaScript**.

---

## Application URLs

| Service | URL |
|---|---|
| **Application (Web UI)** | http://localhost:8000 |
| **API Documentation (Swagger UI)** | http://localhost:8000/docs |
| **Mailpit Email Inbox** | http://localhost:8025 |

---

## Quick Start with Docker Compose (Recommended)

1. Copy environment variables (optional, defaults work out of the box):
   ```bash
   cp .env.example .env
   ```
2. Build and start MySQL 8, Mailpit, and the FastAPI + Frontend application:
   ```bash
   docker compose up --build
   ```
3. On startup, `backend/entrypoint.sh` automatically:
   - Waits for MySQL 8 healthcheck readiness
   - Runs `alembic upgrade head` migrations
   - Auto-seeds realistic sample data (2 recruiters, 1 hiring manager, 5 interviewers, 10 candidates, 4 job roles, availability, slots, interviews across all statuses, feedback, and booking tokens)
   - Starts APScheduler for 24-hour reminder emails and Uvicorn on port `8000`

---

## Demo Credentials (All Roles)

> Or use the **one-click Demo Login buttons** on http://localhost:8000/login

| Role | Email | Password | Dashboard |
|---|---|---|---|
| **Recruiter / Admin** | `ananya.sharma@interviewflow.dev` | `Recruiter123!` | `/recruiter` |
| **Recruiter 2** | `rohan.mehta@interviewflow.dev` | `Recruiter123!` | `/recruiter` |
| **Interviewer (Lead)** | `arjun.nair@interviewflow.dev` | `Interviewer123!` | `/interviewer` |
| **Interviewer (Peer Lock Demo)** | `devansh.joshi@interviewflow.dev` | `Interviewer123!` | `/interviewer` |
| **Interviewer 3** | `priya.iyer@interviewflow.dev` | `Interviewer123!` | `/interviewer` |
| **Interviewer 4** | `kabir.verma@interviewflow.dev` | `Interviewer123!` | `/interviewer` |
| **Interviewer 5** | `sneha.kulkarni@interviewflow.dev` | `Interviewer123!` | `/interviewer` |
| **Candidate Portal** | `aarav.patel@candidates.interviewflow.dev` | `Candidate123!` | `/candidate` |
| **Hiring Manager** | `vikram.kapoor@interviewflow.dev` | `Manager123!` | `/hiring-manager` |

### Sample Self-Service Booking Links (`/book/{token}`)
- Meera Krishnan (Frontend Tech Lead): http://localhost:8000/book/demo-book-meera-frontend
- Ishita Banerjee (Frontend Tech Lead): http://localhost:8000/book/demo-book-ishita-lead
- Divya Nair (Applied ML Engineer): http://localhost:8000/book/demo-book-divya-ml

---

## Reset & Reload Sample Data

Inside the running container or local Python environment:
```bash
python sample_data/seed_cli.py --reset
```

---

## Local Development & Automated Tests

```bash
cd backend
# Activate virtual environment (Windows PowerShell)
.\.venv\Scripts\Activate.ps1

# Run full automated pytest suite (21 tests across single-interviewer & 3-interviewer panel workflows)
pytest -v

# Prepare repeatable 3-interviewer Panel Interview demo scenario (Rahul Sharma)
python ../sample_data/seed_cli.py --panel-demo

# Run locally with SQLite (when Docker/MySQL is unavailable)
$env:DATABASE_URL="sqlite:///./local_dev.db"
$env:EMAIL_DRY_RUN="true"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

---

## Key Implemented Features

- **4 Dedicated Role Dashboards:** Separate UIs and API authorization for **Recruiter**, **Interviewer**, **Candidate**, and **Hiring Manager**.
- **Availability & Slot Generation:** One-time and recurring weekly availability in `Asia/Kolkata` (30, 45, 60-minute slots), overlap validation, editing, deletion, and calendar view.
- **Candidate Self-Service Booking:** Unique cryptographic `/book/{token}` links supporting slot booking, rescheduling, and cancellation without exposing other candidates' data.
- **3-Interviewer Panel Interview Scheduling & Live Rescheduling:**
  - Dynamically intersects active availability across all selected interviewers (never showing slots if any panelist is busy or unavailable).
  - Side-by-side **Three Interviewer Calendars** live view in `/recruiter` -> **Panel Interviews (3-in-1)**.
  - Atomic multi-interviewer booking & `.ics` + email invitations to all 4 participants (candidate + 3 interviewers).
  - Unavailability conflict detection (`Mark Unavailable`) + automatic re-calculation of remaining common free slots + transactional rescheduling that releases old slots, preserves blocked conflicts, prevents double booking, and sends updated `.ics` (`SEQUENCE` incremented) invites to all 4 participants.

### Live Hackathon Panel Demo Sequence
1. Sign in as Recruiter (`ananya.sharma@interviewflow.dev` / `Recruiter123!`) and open **Panel Interviews (3-in-1)**.
2. Click **Setup / Reset Demo (Rahul + 3 Panelists)** to reset Rahul Sharma's 60-min 3-interviewer demo and view the **3 Interviewer Calendars (Live Side-by-Side)** and dynamically intersected **Common Available Slots**.
3. Open Rahul's `/book/demo-panel-rahul-60m` link (or click **Book This Panel Slot** directly) -> confirm booking -> observe all 3 interviewer calendars turn **BOOKED** together and 4 `.ics` invites appear in `/inbox` (or Mailpit `:8025` under Docker).
4. Click **Mark Unavailable** on one of the 3 panelists -> panel immediately flags `Conflict Detected — Needs Reschedule`.
5. Open **Find Common Slot & Reschedule**, pick a newly computed common slot across all 3 panelists, and confirm -> old slot is released for the available panelists (blocked slot stays blocked), the new slot turns **BOOKED** across all 3 calendars, and updated `.ics` invites go to all 4 participants.
- **Double-Booking Prevention:** Atomic transactions with `SELECT ... FOR UPDATE`, conditional slot updates, and unique database constraints (`uq_interview_active_slot`), verified under concurrent multi-threaded booking tests.
- **RFC 5545 `.ics` Calendar Invites:** Generated with `icalendar` using stable `UID`s and incrementing `SEQUENCE` numbers for booking, reschedule, and cancellation (`METHOD:CANCEL`).
- **Mailpit Notifications & 24h Reminders:** Automated SMTP emails with `.ics` attachments and APScheduler 24-hour reminder dispatch deduplicated via `notifications.dedup_key`.
- **Independent Feedback Protection:** Structured 1–5 evaluations (Technical Knowledge, Communication Skills, Problem-Solving Ability, Team/Cultural Fit + Recommendation & Comments) where peer feedback is strictly blocked by the backend until the viewing interviewer submits their own.
- **Recruitment Status Board & Exports:** 5-column pipeline board highlighting completed interviews missing feedback, filters (Recruiter, Role, Status, Date Range), Interviewer Workload stats, Candidate Comparison Matrix, Panel Interviews, and multi-sheet OpenPyXL `.xlsx` export.
