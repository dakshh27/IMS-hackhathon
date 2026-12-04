"""Realistic sample data seeder and reset helper for InterviewFlow (Asia/Kolkata timezone)."""

from datetime import date, time, timedelta
import secrets
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Availability,
    AvailabilityType,
    BookingToken,
    Candidate,
    CandidateStage,
    Feedback,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    InterviewType,
    Interviewer,
    JobRole,
    Notification,
    RecommendationType,
    Recruiter,
    ReschedulingHistory,
    SlotStatus,
    User,
    UserRole,
)
from app.security.password import hash_password
from app.services.availability_service import _generate_slots_for_availability
from app.utils.timezone import ist_date_time_to_utc, ist_today, utc_now


def reset_database_data(db: Session) -> None:
    """Clear all rows in dependency order so sample data can be cleanly reloaded."""
    for model in [
        Notification,
        ReschedulingHistory,
        Feedback,
        BookingToken,
        InterviewParticipant,
        Interview,
        InterviewSlot,
        Availability,
        Candidate,
        JobRole,
        Interviewer,
        Recruiter,
        User,
    ]:
        db.execute(delete(model))
    db.commit()


def seed_database(db: Session, reset: bool = False) -> dict:
    """Populate realistic synthetic InterviewFlow sample data if empty (or after reset)."""
    if reset:
        reset_database_data(db)

    existing_users = db.execute(select(User.id).limit(1)).scalar_one_or_none()
    if existing_users is not None:
        return {"seeded": False, "reason": "Database already contains data"}

    today = ist_today()
    now = utc_now()

    # 1. Recruiters (2)
    recruiter_specs = [
        ("ananya.sharma@interviewflow.dev", "Ananya Sharma", "Lead Technical Recruiter", "Engineering Talent", "+91-98000-11001"),
        ("rohan.mehta@interviewflow.dev", "Rohan Mehta", "Senior Talent Partner", "Product & Infra", "+91-98000-11002"),
    ]
    recruiters: list[Recruiter] = []
    for email, name, title, dept, phone in recruiter_specs:
        u = User(
            email=email,
            full_name=name,
            password_hash=hash_password("Recruiter123!"),
            role=UserRole.RECRUITER,
            timezone="Asia/Kolkata",
        )
        db.add(u)
        db.flush()
        r = Recruiter(user_id=u.id, department=dept, title=title, phone=phone)
        db.add(r)
        db.flush()
        recruiters.append(r)

    # 2. Hiring Manager (1)
    hm_user = User(
        email="vikram.kapoor@interviewflow.dev",
        full_name="Vikram Kapoor",
        password_hash=hash_password("Manager123!"),
        role=UserRole.HIRING_MANAGER,
        timezone="Asia/Kolkata",
    )
    db.add(hm_user)
    db.flush()

    # 3. Interviewers (5)
    interviewer_specs = [
        ("arjun.nair@interviewflow.dev", "Arjun Nair", "Platform Engineering", "Staff Backend Engineer", ["Python", "FastAPI", "MySQL", "Distributed Systems"], 45),
        ("priya.iyer@interviewflow.dev", "Priya Iyer", "Core Product", "Principal Frontend Architect", ["JavaScript", "HTML5/CSS3", "Design Systems", "Accessibility"], 45),
        ("kabir.verma@interviewflow.dev", "Kabir Verma", "AI & Data", "Senior ML Engineer", ["PyTorch", "NLP", "MLOps", "System Design"], 60),
        ("sneha.kulkarni@interviewflow.dev", "Sneha Kulkarni", "Cloud Infrastructure", "Staff SRE", ["Docker", "Kubernetes", "Terraform", "Observability"], 45),
        ("devansh.joshi@interviewflow.dev", "Devansh Joshi", "Engineering Leadership", "Principal Architect", ["Architecture", "Leadership", "Scalability", "Security"], 30),
    ]
    interviewers: list[Interviewer] = []
    for idx, (email, name, dept, title, skills, dur) in enumerate(interviewer_specs, start=1):
        u = User(
            email=email,
            full_name=name,
            password_hash=hash_password("Interviewer123!"),
            role=UserRole.INTERVIEWER,
            timezone="Asia/Kolkata",
        )
        db.add(u)
        db.flush()
        iv = Interviewer(
            user_id=u.id,
            department=dept,
            title=title,
            skills=skills,
            meeting_link=f"https://meet.interviewflow.local/panel-{idx}",
            default_duration_minutes=dur,
            is_accepting_interviews=True,
        )
        db.add(iv)
        db.flush()
        interviewers.append(iv)

    # 4. Job Roles (4)
    role_specs = [
        ("Senior Backend Engineer", "Platform Engineering", "Senior", "Build high-throughput APIs and reliable MySQL data pipelines."),
        ("Frontend Tech Lead", "Core Product", "Lead", "Architect accessible, responsive web applications and design systems."),
        ("Applied ML Engineer", "AI & Data", "Senior", "Train, evaluate, and deploy production inference pipelines."),
        ("Site Reliability Engineer", "Cloud Infrastructure", "Mid-Senior", "Own container orchestration, SLAs, and incident automation."),
    ]
    job_roles: list[JobRole] = []
    for title, dept, level, desc in role_specs:
        jr = JobRole(
            title=title,
            department=dept,
            level=level,
            description=desc,
            hiring_manager_id=hm_user.id,
            is_active=True,
        )
        db.add(jr)
        db.flush()
        job_roles.append(jr)

    # 5. Availability across a sample week (recurring + one-time) and generate slots
    # Give each interviewer recurring availability across upcoming weekdays + one-time slots
    for idx, iv in enumerate(interviewers):
        weekdays = [(today + timedelta(days=d)).weekday() for d in range(1, 6)]
        unique_weekdays = list(dict.fromkeys(weekdays))[:3]
        for wd in unique_weekdays:
            av_rec = Availability(
                interviewer_id=iv.id,
                availability_type=AvailabilityType.RECURRING,
                day_of_week=wd,
                start_time=time(10, 0),
                end_time=time(13, 0),
                duration_minutes=iv.default_duration_minutes,
                buffer_minutes=0,
                effective_from=today,
                effective_until=today + timedelta(days=21),
                is_active=True,
            )
            db.add(av_rec)
            db.flush()
            _generate_slots_for_availability(db, av_rec, days_ahead=14)

        # Afternoon one-time block two days from today
        one_time_date = today + timedelta(days=2 + (idx % 3))
        av_one = Availability(
            interviewer_id=iv.id,
            availability_type=AvailabilityType.ONE_TIME,
            specific_date=one_time_date,
            start_time=time(15, 0),
            end_time=time(17, 0),
            duration_minutes=45,
            buffer_minutes=0,
            is_active=True,
        )
        db.add(av_one)
        db.flush()
        _generate_slots_for_availability(db, av_one, days_ahead=14)

    # 6. Candidates (10)
    candidate_specs = [
        ("Aarav Patel", "aarav.patel@candidates.interviewflow.dev", "+91-99100-20001", 0, 0, 0, CandidateStage.SCHEDULED),
        ("Meera Krishnan", "meera.krishnan@candidates.interviewflow.dev", "+91-99100-20002", 1, 0, 1, CandidateStage.INVITED),
        ("Siddharth Rao", "siddharth.rao@candidates.interviewflow.dev", "+91-99100-20003", 0, 1, 0, CandidateStage.COMPLETED),
        ("Neha Gupta", "neha.gupta@candidates.interviewflow.dev", "+91-99100-20004", 2, 0, 2, CandidateStage.COMPLETED),
        ("Rohan Deshmukh", "rohan.deshmukh@candidates.interviewflow.dev", "+91-99100-20005", 3, 1, 3, CandidateStage.SCHEDULED),
        ("Ishita Banerjee", "ishita.banerjee@candidates.interviewflow.dev", "+91-99100-20006", 1, 1, 1, CandidateStage.INVITED),
        ("Karan Malhotra", "karan.malhotra@candidates.interviewflow.dev", "+91-99100-20007", 0, 0, 4, CandidateStage.ADVANCE),
        ("Divya Nair", "divya.nair@candidates.interviewflow.dev", "+91-99100-20008", 2, 1, 2, CandidateStage.INVITED),
        ("Aditya Kulkarni", "aditya.kulkarni@candidates.interviewflow.dev", "+91-99100-20009", 3, 0, 3, CandidateStage.NEW),
        ("Tanvi Joshi", "tanvi.joshi@candidates.interviewflow.dev", "+91-99100-20010", 0, 1, 0, CandidateStage.HOLD),
    ]

    candidates: list[Candidate] = []
    cand_pw_hash = hash_password("Candidate123!")
    for name, email, phone, role_idx, rec_idx, iv_idx, stage in candidate_specs:
        cu = User(
            email=email,
            full_name=name,
            password_hash=cand_pw_hash,
            role=UserRole.CANDIDATE,
            timezone="Asia/Kolkata",
        )
        db.add(cu)
        db.flush()
        c = Candidate(
            user_id=cu.id,
            full_name=name,
            email=email,
            phone=phone,
            job_role_id=job_roles[role_idx].id,
            recruiter_id=recruiters[rec_idx].id,
            assigned_interviewer_id=interviewers[iv_idx].id,
            resume_url=f"https://resumes.interviewflow.local/{email.split('@')[0]}.pdf",
            notes=f"Strong profile for {job_roles[role_idx].title}.",
            stage=stage,
            is_archived=False,
        )
        db.add(c)
        db.flush()
        candidates.append(c)

    # Helper to grab next available slot for an interviewer
    def claim_future_slot(interviewer_id: int, duration: int | None = None) -> InterviewSlot:
        q = (
            select(InterviewSlot)
            .where(
                InterviewSlot.interviewer_id == interviewer_id,
                InterviewSlot.status == SlotStatus.AVAILABLE,
                InterviewSlot.start_at_utc > now,
            )
            .order_by(InterviewSlot.start_at_utc)
        )
        if duration:
            q = q.where(InterviewSlot.duration_minutes == duration)
        slot = db.execute(q.limit(1)).scalar_one()
        slot.status = SlotStatus.BOOKED
        db.flush()
        return slot

    # 7. Create sample interviews across ALL statuses + Booking Tokens
    # A) Upcoming SCHEDULED interview within 23 hours for Aarav Patel (great for testing 24h reminders!)
    slot_aarav = claim_future_slot(interviewers[0].id, 45)
    iv_aarav = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[0].id,
        job_role_id=candidates[0].job_role_id,
        recruiter_id=candidates[0].recruiter_id,
        primary_interviewer_id=interviewers[0].id,
        slot_id=slot_aarav.id,
        active_lock_key=1,
        title=f"{job_roles[0].title} Interview - {candidates[0].full_name}",
        interview_type=InterviewType.TECHNICAL,
        scheduled_start_utc=now + timedelta(hours=18),
        scheduled_end_utc=now + timedelta(hours=18, minutes=45),
        duration_minutes=45,
        meeting_link="https://meet.interviewflow.local/panel-1/aarav",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.SCHEDULED,
        ics_sequence=0,
        notes="Focus on distributed systems and database locking.",
    )
    db.add(iv_aarav)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_aarav.id, interviewer_id=interviewers[0].id, is_lead=True, rsvp_status="accepted"))
    db.add(BookingToken(
        token="demo-token-aarav-booked",
        candidate_id=candidates[0].id,
        interviewer_id=interviewers[0].id,
        job_role_id=candidates[0].job_role_id,
        interview_type=InterviewType.TECHNICAL,
        duration_minutes=45,
        interview_id=iv_aarav.id,
        is_used=True,
        used_at_utc=now - timedelta(days=1),
        expires_at_utc=now + timedelta(days=14),
    ))

    # B) COMPLETED Panel Interview missing peer feedback (Siddharth Rao: Arjun submitted, Devansh pending!)
    past_start_1 = ist_date_time_to_utc(today - timedelta(days=2), time(11, 0))
    iv_siddharth = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[2].id,
        job_role_id=candidates[2].job_role_id,
        recruiter_id=candidates[2].recruiter_id,
        primary_interviewer_id=interviewers[0].id,
        slot_id=None,
        active_lock_key=None,
        title=f"Panel System Design - {candidates[2].full_name}",
        interview_type=InterviewType.PANEL,
        scheduled_start_utc=past_start_1,
        scheduled_end_utc=past_start_1 + timedelta(minutes=60),
        duration_minutes=60,
        meeting_link="https://meet.interviewflow.local/panel-1/siddharth",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.COMPLETED,
        ics_sequence=0,
        notes="Panel interview with Arjun Nair and Devansh Joshi.",
    )
    db.add(iv_siddharth)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_siddharth.id, interviewer_id=interviewers[0].id, is_lead=True, rsvp_status="accepted"))
    db.add(InterviewParticipant(interview_id=iv_siddharth.id, interviewer_id=interviewers[4].id, is_lead=False, rsvp_status="accepted"))
    db.add(Feedback(
        interview_id=iv_siddharth.id,
        interviewer_id=interviewers[0].id,
        technical_knowledge=5,
        communication_skills=4,
        problem_solving_ability=5,
        team_cultural_fit=4,
        overall_score=4.5,
        recommendation=RecommendationType.ADVANCE,
        comments="Deep understanding of database transactions, indexing, and API idempotency.",
        submitted_at_utc=past_start_1 + timedelta(hours=2),
    ))

    # C) COMPLETED Interview completely missing feedback (Neha Gupta - highlighted as Feedback Pending!)
    past_start_2 = ist_date_time_to_utc(today - timedelta(days=1), time(14, 0))
    iv_neha = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[3].id,
        job_role_id=candidates[3].job_role_id,
        recruiter_id=candidates[3].recruiter_id,
        primary_interviewer_id=interviewers[2].id,
        slot_id=None,
        active_lock_key=None,
        title=f"{job_roles[2].title} Interview - {candidates[3].full_name}",
        interview_type=InterviewType.TECHNICAL,
        scheduled_start_utc=past_start_2,
        scheduled_end_utc=past_start_2 + timedelta(minutes=60),
        duration_minutes=60,
        meeting_link="https://meet.interviewflow.local/panel-3/neha",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.COMPLETED,
        ics_sequence=0,
        notes="ML architecture and model evaluation walkthrough.",
    )
    db.add(iv_neha)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_neha.id, interviewer_id=interviewers[2].id, is_lead=True, rsvp_status="accepted"))

    # D) COMPLETED Interview with ALL feedback submitted (Karan Malhotra -> Advance)
    past_start_3 = ist_date_time_to_utc(today - timedelta(days=3), time(16, 0))
    iv_karan = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[6].id,
        job_role_id=candidates[6].job_role_id,
        recruiter_id=candidates[6].recruiter_id,
        primary_interviewer_id=interviewers[4].id,
        slot_id=None,
        active_lock_key=None,
        title=f"Architecture Final - {candidates[6].full_name}",
        interview_type=InterviewType.FINAL,
        scheduled_start_utc=past_start_3,
        scheduled_end_utc=past_start_3 + timedelta(minutes=30),
        duration_minutes=30,
        meeting_link="https://meet.interviewflow.local/panel-5/karan",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.COMPLETED,
        ics_sequence=0,
    )
    db.add(iv_karan)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_karan.id, interviewer_id=interviewers[4].id, is_lead=True, rsvp_status="accepted"))
    db.add(Feedback(
        interview_id=iv_karan.id,
        interviewer_id=interviewers[4].id,
        technical_knowledge=5,
        communication_skills=5,
        problem_solving_ability=4,
        team_cultural_fit=5,
        overall_score=4.75,
        recommendation=RecommendationType.ADVANCE,
        comments="Exceptional architectural clarity and strong ownership mindset.",
        submitted_at_utc=past_start_3 + timedelta(hours=1),
    ))

    # E) RESCHEDULED Interview (Rohan Deshmukh)
    slot_rohan = claim_future_slot(interviewers[3].id, 45)
    old_start = slot_rohan.start_at_utc - timedelta(days=1)
    iv_rohan = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[4].id,
        job_role_id=candidates[4].job_role_id,
        recruiter_id=candidates[4].recruiter_id,
        primary_interviewer_id=interviewers[3].id,
        slot_id=slot_rohan.id,
        active_lock_key=1,
        title=f"{job_roles[3].title} Interview - {candidates[4].full_name}",
        interview_type=InterviewType.TECHNICAL,
        scheduled_start_utc=slot_rohan.start_at_utc,
        scheduled_end_utc=slot_rohan.end_at_utc,
        duration_minutes=45,
        meeting_link="https://meet.interviewflow.local/panel-4/rohan",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.RESCHEDULED,
        ics_sequence=1,
        notes="Rescheduled per candidate request.",
    )
    db.add(iv_rohan)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_rohan.id, interviewer_id=interviewers[3].id, is_lead=True, rsvp_status="accepted"))
    db.add(ReschedulingHistory(
        interview_id=iv_rohan.id,
        previous_slot_id=None,
        new_slot_id=slot_rohan.id,
        previous_start_utc=old_start,
        previous_end_utc=old_start + timedelta(minutes=45),
        new_start_utc=slot_rohan.start_at_utc,
        new_end_utc=slot_rohan.end_at_utc,
        changed_by_user_id=candidates[4].user_id,
        changed_by_role="candidate",
        reason="Shifted by 1 day due to prior work commitment",
    ))

    # F) CANCELLED Interview (Tanvi Joshi)
    cancel_start = ist_date_time_to_utc(today + timedelta(days=4), time(12, 0))
    iv_tanvi = Interview(
        uid=f"interview-{uuid.uuid4()}@interviewflow.local",
        candidate_id=candidates[9].id,
        job_role_id=candidates[9].job_role_id,
        recruiter_id=candidates[9].recruiter_id,
        primary_interviewer_id=interviewers[0].id,
        slot_id=None,
        active_lock_key=None,
        title=f"{job_roles[0].title} Screening - {candidates[9].full_name}",
        interview_type=InterviewType.SCREENING,
        scheduled_start_utc=cancel_start,
        scheduled_end_utc=cancel_start + timedelta(minutes=45),
        duration_minutes=45,
        meeting_link="https://meet.interviewflow.local/panel-1/tanvi",
        location="Virtual - InterviewFlow Meet",
        status=InterviewStatus.CANCELLED,
        ics_sequence=1,
        cancelled_reason="Candidate accepted another internal team transfer",
    )
    db.add(iv_tanvi)
    db.flush()
    db.add(InterviewParticipant(interview_id=iv_tanvi.id, interviewer_id=interviewers[0].id, is_lead=True, rsvp_status="declined"))

    # G) Unused active self-service Booking Tokens for invited candidates (Meera, Ishita, Divya)
    demo_tokens = [
        (candidates[1], interviewers[1], 45, InterviewType.TECHNICAL, "demo-book-meera-frontend"),
        (candidates[5], interviewers[1], 45, InterviewType.SYSTEM_DESIGN, "demo-book-ishita-lead"),
        (candidates[7], interviewers[2], 60, InterviewType.TECHNICAL, "demo-book-divya-ml"),
    ]
    for cand, iv, dur, itype, tok in demo_tokens:
        db.add(
            BookingToken(
                token=tok,
                candidate_id=cand.id,
                interviewer_id=iv.id,
                panel_interviewer_ids=[],
                job_role_id=cand.job_role_id,
                interview_type=itype,
                duration_minutes=dur,
                expires_at_utc=now + timedelta(days=14),
            )
        )

    db.commit()
    return {
        "seeded": True,
        "recruiters": len(recruiters),
        "interviewers": len(interviewers),
        "candidates": len(candidates),
        "job_roles": len(job_roles),
    }
