"""Dashboard metrics, status board, workload analytics, and candidate comparison service."""

from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Candidate,
    Feedback,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    Interviewer,
    JobRole,
    Recruiter,
    SlotStatus,
)
from app.schemas.booking import InterviewOut, ParticipantOut, RescheduleHistoryOut
from app.schemas.dashboard import (
    CandidateComparisonRowOut,
    DashboardMetricsOut,
    DashboardOverviewOut,
    InterviewerWorkloadOut,
    StatusBoardColumnOut,
)
from app.utils.timezone import format_ist_iso, ist_date_time_to_utc, utc_now, utc_to_ist
from app.services.panel_service import evaluate_panel_interview_conflicts


def serialize_interview(interview: Interview, db: Optional[Session] = None) -> InterviewOut:
    start_ist_dt = utc_to_ist(interview.scheduled_start_utc)
    end_ist_dt = utc_to_ist(interview.scheduled_end_utc)

    date_ist = start_ist_dt.strftime("%Y-%m-%d") if start_ist_dt else ""
    time_range_ist = (
        f"{start_ist_dt.strftime('%I:%M %p')} – {end_ist_dt.strftime('%I:%M %p')} IST"
        if start_ist_dt and end_ist_dt
        else ""
    )

    feedback_by_iv = {f.interviewer_id for f in (interview.feedbacks or [])}
    participants_out: list[ParticipantOut] = []
    for p in interview.participants or []:
        if p.interviewer and p.interviewer.user:
            participants_out.append(
                ParticipantOut(
                    interviewer_id=p.interviewer_id,
                    full_name=p.interviewer.user.full_name,
                    email=p.interviewer.user.email,
                    title=p.interviewer.title,
                    is_lead=p.is_lead,
                    rsvp_status=p.rsvp_status,
                    slot_id=p.slot_id,
                    has_submitted_feedback=p.interviewer_id in feedback_by_iv,
                )
            )

    expected_feedback_count = max(len(participants_out), 1)
    feedback_count = len(interview.feedbacks or [])
    feedback_pending = (
        interview.status == InterviewStatus.COMPLETED
        and feedback_count < expected_feedback_count
    )

    needs_reschedule = False
    conflict_details: list[str] = []
    if (
        db is not None
        and len(participants_out) > 1
        and interview.status in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}
    ):
        panel_status = evaluate_panel_interview_conflicts(db, interview)
        needs_reschedule = panel_status.needs_reschedule
        conflict_details = [
            f"{u.interviewer_name}: {u.reason}" for u in panel_status.unavailable_interviewers
        ]

    history_out = [
        RescheduleHistoryOut(
            id=h.id,
            previous_start_ist=format_ist_iso(h.previous_start_utc) or "",
            previous_end_ist=format_ist_iso(h.previous_end_utc) or "",
            new_start_ist=format_ist_iso(h.new_start_utc) or "",
            new_end_ist=format_ist_iso(h.new_end_utc) or "",
            changed_by_role=h.changed_by_role,
            reason=h.reason,
            created_at_ist=format_ist_iso(h.created_at) or "",
        )
        for h in sorted(interview.rescheduling_history or [], key=lambda x: x.created_at, reverse=True)
    ]

    return InterviewOut(
        id=interview.id,
        uid=interview.uid,
        candidate_id=interview.candidate_id,
        candidate_name=interview.candidate.full_name if interview.candidate else "",
        candidate_email=interview.candidate.email if interview.candidate else "",
        job_role_id=interview.job_role_id,
        job_role_title=interview.job_role.title if interview.job_role else "",
        recruiter_id=interview.recruiter_id,
        recruiter_name=(
            interview.recruiter.user.full_name
            if interview.recruiter and interview.recruiter.user
            else ""
        ),
        primary_interviewer_id=interview.primary_interviewer_id,
        primary_interviewer_name=(
            interview.primary_interviewer.user.full_name
            if interview.primary_interviewer and interview.primary_interviewer.user
            else ""
        ),
        slot_id=interview.slot_id,
        title=interview.title,
        interview_type=interview.interview_type,
        scheduled_start_utc=interview.scheduled_start_utc,
        scheduled_end_utc=interview.scheduled_end_utc,
        scheduled_start_ist=format_ist_iso(interview.scheduled_start_utc) or "",
        scheduled_end_ist=format_ist_iso(interview.scheduled_end_utc) or "",
        date_ist=date_ist,
        time_range_ist=time_range_ist,
        duration_minutes=interview.duration_minutes,
        meeting_link=interview.meeting_link,
        location=interview.location,
        status=interview.status,
        ics_sequence=interview.ics_sequence,
        notes=interview.notes,
        cancelled_reason=interview.cancelled_reason,
        participants=participants_out,
        feedback_count=feedback_count,
        expected_feedback_count=expected_feedback_count,
        feedback_pending=feedback_pending,
        needs_reschedule=needs_reschedule,
        conflict_details=conflict_details,
        rescheduling_history=history_out,
    )


def get_dashboard_overview(
    db: Session,
    recruiter_id: Optional[int] = None,
    job_role_id: Optional[int] = None,
    status_filter: Optional[InterviewStatus] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    interviewer_id: Optional[int] = None,
) -> DashboardOverviewOut:
    stmt = (
        select(Interview)
        .options(
            joinedload(Interview.candidate),
            joinedload(Interview.job_role),
            joinedload(Interview.recruiter).joinedload(Recruiter.user),
            joinedload(Interview.primary_interviewer).joinedload(Interviewer.user),
            joinedload(Interview.participants)
            .joinedload(InterviewParticipant.interviewer)
            .joinedload(Interviewer.user),
            joinedload(Interview.feedbacks),
            joinedload(Interview.rescheduling_history),
        )
        .order_by(Interview.scheduled_start_utc.desc())
    )

    if recruiter_id is not None:
        stmt = stmt.where(Interview.recruiter_id == recruiter_id)
    if job_role_id is not None:
        stmt = stmt.where(Interview.job_role_id == job_role_id)
    if status_filter is not None:
        stmt = stmt.where(Interview.status == status_filter)
    if date_from is not None:
        start_utc = ist_date_time_to_utc(date_from, time(0, 0, 0))
        stmt = stmt.where(Interview.scheduled_start_utc >= start_utc)
    if date_to is not None:
        end_utc = ist_date_time_to_utc(date_to, time(23, 59, 59))
        stmt = stmt.where(Interview.scheduled_start_utc <= end_utc)

    interviews = db.execute(stmt).unique().scalars().all()
    if interviewer_id is not None:
        interviews = [
            iv
            for iv in interviews
            if iv.primary_interviewer_id == interviewer_id
            or any(p.interviewer_id == interviewer_id for p in iv.participants)
        ]

    serialized = [serialize_interview(iv, db=db) for iv in interviews]
    now = utc_now()

    cand_stmt = select(Candidate).where(Candidate.is_archived.is_(False))
    if recruiter_id is not None:
        cand_stmt = cand_stmt.where(Candidate.recruiter_id == recruiter_id)
    if job_role_id is not None:
        cand_stmt = cand_stmt.where(Candidate.job_role_id == job_role_id)
    total_candidates = len(db.execute(cand_stmt).scalars().all())

    scheduled_list = [i for i in serialized if i.status == InterviewStatus.SCHEDULED]
    completed_list = [i for i in serialized if i.status == InterviewStatus.COMPLETED]
    feedback_pending_list = [i for i in serialized if i.feedback_pending]
    rescheduled_list = [i for i in serialized if i.status == InterviewStatus.RESCHEDULED]
    cancelled_list = [i for i in serialized if i.status == InterviewStatus.CANCELLED]
    upcoming_list = [
        i
        for i in serialized
        if i.status in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}
        and i.scheduled_start_utc > now
    ]

    metrics = DashboardMetricsOut(
        total_candidates=total_candidates,
        total_interviews=len(serialized),
        scheduled_interviews=len(scheduled_list),
        upcoming_interviews=len(upcoming_list),
        completed_interviews=len(completed_list),
        feedback_pending_count=len(feedback_pending_list),
        cancelled_interviews=len(cancelled_list),
        rescheduled_interviews=len(rescheduled_list),
    )

    board = StatusBoardColumnOut(
        scheduled=scheduled_list,
        completed=completed_list,
        feedback_pending=feedback_pending_list,
        rescheduled=rescheduled_list,
        cancelled=cancelled_list,
    )

    return DashboardOverviewOut(metrics=metrics, status_board=board, interviews=serialized)


def get_interviewer_workload(db: Session) -> list[InterviewerWorkloadOut]:
    now = utc_now()
    interviewers = (
        db.execute(
            select(Interviewer)
            .options(joinedload(Interviewer.user))
            .order_by(Interviewer.id)
        )
        .unique()
        .scalars()
        .all()
    )

    interviews = (
        db.execute(
            select(Interview).options(
                joinedload(Interview.participants),
                joinedload(Interview.feedbacks),
            )
        )
        .unique()
        .scalars()
        .all()
    )

    available_slots = db.execute(
        select(InterviewSlot).where(
            InterviewSlot.status == SlotStatus.AVAILABLE,
            InterviewSlot.start_at_utc > now,
        )
    ).scalars().all()

    slot_counts: dict[int, int] = {}
    for s in available_slots:
        slot_counts[s.interviewer_id] = slot_counts.get(s.interviewer_id, 0) + 1

    rows: list[InterviewerWorkloadOut] = []
    for iv in interviewers:
        assigned = [
            i
            for i in interviews
            if i.primary_interviewer_id == iv.id
            or any(p.interviewer_id == iv.id for p in i.participants)
        ]
        upcoming = [
            i
            for i in assigned
            if i.status in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}
            and i.scheduled_start_utc > now
        ]
        completed = [i for i in assigned if i.status == InterviewStatus.COMPLETED]
        submitted = sum(
            1 for i in assigned if any(f.interviewer_id == iv.id for f in i.feedbacks)
        )
        pending = sum(
            1
            for i in completed
            if not any(f.interviewer_id == iv.id for f in i.feedbacks)
        )
        rows.append(
            InterviewerWorkloadOut(
                interviewer_id=iv.id,
                interviewer_name=iv.user.full_name if iv.user else f"Interviewer #{iv.id}",
                title=iv.title,
                department=iv.department,
                total_assigned=len(assigned),
                upcoming_count=len(upcoming),
                completed_count=len(completed),
                feedback_submitted_count=submitted,
                feedback_pending_count=pending,
                available_slots_count=slot_counts.get(iv.id, 0),
            )
        )
    return rows


def get_candidate_comparison(
    db: Session, job_role_id: Optional[int] = None
) -> list[CandidateComparisonRowOut]:
    stmt = (
        select(Candidate)
        .options(
            joinedload(Candidate.job_role),
            joinedload(Candidate.interviews).joinedload(Interview.feedbacks),
        )
        .where(Candidate.is_archived.is_(False))
        .order_by(Candidate.id)
    )
    if job_role_id is not None:
        stmt = stmt.where(Candidate.job_role_id == job_role_id)

    candidates = db.execute(stmt).unique().scalars().all()
    rows: list[CandidateComparisonRowOut] = []

    for c in candidates:
        all_fb: list[Feedback] = []
        for iv in c.interviews:
            all_fb.extend(iv.feedbacks)

        if all_fb:
            n = len(all_fb)
            avg_tech = round(sum(f.technical_knowledge for f in all_fb) / n, 2)
            avg_comm = round(sum(f.communication_skills for f in all_fb) / n, 2)
            avg_prob = round(sum(f.problem_solving_ability for f in all_fb) / n, 2)
            avg_fit = round(sum(f.team_cultural_fit for f in all_fb) / n, 2)
            overall = round(sum(f.overall_score for f in all_fb) / n, 2)
            recs = [f.recommendation.value for f in all_fb]
        else:
            avg_tech = avg_comm = avg_prob = avg_fit = overall = None
            recs = []

        rows.append(
            CandidateComparisonRowOut(
                candidate_id=c.id,
                candidate_name=c.full_name,
                email=c.email,
                job_role_title=c.job_role.title if c.job_role else "",
                stage=c.stage.value,
                interviews_count=len(c.interviews),
                feedback_count=len(all_fb),
                avg_technical=avg_tech,
                avg_communication=avg_comm,
                avg_problem_solving=avg_prob,
                avg_cultural_fit=avg_fit,
                overall_average=overall,
                recommendations=recs,
            )
        )

    rows.sort(key=lambda r: (r.overall_average is not None, r.overall_average or 0), reverse=True)
    return rows
