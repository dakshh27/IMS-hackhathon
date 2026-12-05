"""Interview lifecycle endpoints: listing, direct booking, reschedule, cancel, status, and .ics download."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    CandidateStage,
    Interview,
    InterviewParticipant,
    InterviewStatus,
    Interviewer,
    Recruiter,
    User,
    UserRole,
)
from app.schemas.booking import (
    DirectInterviewCreateRequest,
    InterviewCancelRequest,
    InterviewOut,
    InterviewRescheduleRequest,
    InterviewStatusUpdateRequest,
)
from app.security.dependencies import get_current_user, require_roles
from app.services.booking_service import (
    book_slot_direct,
    cancel_interview,
    reschedule_interview,
)
from app.services.calendar_service import build_interview_ics
from app.services.dashboard_service import serialize_interview

router = APIRouter(prefix="/api/interviews", tags=["Interviews"])


def _load_interview_or_404(db: Session, interview_id: int) -> Interview:
    iv = (
        db.execute(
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
            .where(Interview.id == interview_id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found")
    return iv


def _assert_can_access_interview(user: User, iv: Interview) -> None:
    if user.role in {UserRole.RECRUITER, UserRole.HIRING_MANAGER}:
        return
    if user.role == UserRole.INTERVIEWER:
        if not user.interviewer_profile:
            raise HTTPException(status_code=403, detail="Access denied")
        iv_id = user.interviewer_profile.id
        if iv.primary_interviewer_id == iv_id or any(
            p.interviewer_id == iv_id for p in iv.participants
        ):
            return
        raise HTTPException(status_code=403, detail="Not assigned to this interview")
    if user.role == UserRole.CANDIDATE:
        if not user.candidate_profile or iv.candidate_id != user.candidate_profile.id:
            raise HTTPException(status_code=403, detail="Cannot access another candidate's interview")
        return
    raise HTTPException(status_code=403, detail="Access denied")


@router.get("", response_model=list[InterviewOut])
def list_interviews(
    status_filter: Optional[InterviewStatus] = Query(default=None, alias="status"),
    job_role_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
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
    if status_filter is not None:
        stmt = stmt.where(Interview.status == status_filter)
    if job_role_id is not None:
        stmt = stmt.where(Interview.job_role_id == job_role_id)

    interviews = db.execute(stmt).unique().scalars().all()

    if current_user.role == UserRole.INTERVIEWER:
        iv_id = current_user.interviewer_profile.id if current_user.interviewer_profile else -1
        interviews = [
            i
            for i in interviews
            if i.primary_interviewer_id == iv_id
            or any(p.interviewer_id == iv_id for p in i.participants)
        ]
    elif current_user.role == UserRole.CANDIDATE:
        cand_id = current_user.candidate_profile.id if current_user.candidate_profile else -1
        interviews = [i for i in interviews if i.candidate_id == cand_id]

    return [serialize_interview(i, db=db) for i in interviews]


@router.get("/{interview_id}", response_model=InterviewOut)
def get_interview(
    interview_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    iv = _load_interview_or_404(db, interview_id)
    _assert_can_access_interview(current_user, iv)
    return serialize_interview(iv, db=db)


@router.post("", response_model=InterviewOut, status_code=status.HTTP_201_CREATED)
def create_direct_interview(
    payload: DirectInterviewCreateRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    iv = book_slot_direct(
        db=db,
        candidate_id=payload.candidate_id,
        slot_id=payload.slot_id,
        start_at_utc=payload.start_at_utc,
        panel_interviewer_ids=payload.panel_interviewer_ids,
        interview_type=payload.interview_type,
        notes=payload.notes,
    )
    return serialize_interview(iv, db=db)


@router.post("/{interview_id}/reschedule", response_model=InterviewOut)
def reschedule_existing_interview(
    interview_id: int,
    payload: InterviewRescheduleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    iv = _load_interview_or_404(db, interview_id)
    _assert_can_access_interview(current_user, iv)
    if current_user.role == UserRole.HIRING_MANAGER:
        raise HTTPException(status_code=403, detail="Hiring managers cannot reschedule interviews")

    updated = reschedule_interview(
        db=db,
        interview_id=interview_id,
        new_slot_id=payload.new_slot_id,
        new_start_at_utc=payload.new_start_at_utc,
        changed_by_user_id=current_user.id,
        changed_by_role=current_user.role.value,
        reason=payload.reason,
    )
    return serialize_interview(updated, db=db)


@router.post("/{interview_id}/cancel", response_model=InterviewOut)
def cancel_existing_interview(
    interview_id: int,
    payload: InterviewCancelRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    iv = _load_interview_or_404(db, interview_id)
    if current_user.role == UserRole.RECRUITER:
        pass
    elif current_user.role == UserRole.CANDIDATE and current_user.candidate_profile:
        if iv.candidate_id != current_user.candidate_profile.id:
            raise HTTPException(status_code=403, detail="Cannot cancel another candidate's interview")
    else:
        raise HTTPException(
            status_code=403,
            detail="Only recruiters or the scheduled candidate can cancel an interview",
        )

    cancelled = cancel_interview(db=db, interview_id=interview_id, reason=payload.reason)
    return serialize_interview(cancelled)


@router.patch("/{interview_id}/status", response_model=InterviewOut)
def update_interview_status(
    interview_id: int,
    payload: InterviewStatusUpdateRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.INTERVIEWER)),
    db: Session = Depends(get_db),
):
    iv = _load_interview_or_404(db, interview_id)
    _assert_can_access_interview(current_user, iv)

    if payload.status == InterviewStatus.CANCELLED:
        cancelled = cancel_interview(db=db, interview_id=interview_id, reason=payload.notes)
        return serialize_interview(cancelled)

    iv.status = payload.status
    if payload.status == InterviewStatus.COMPLETED:
        iv.active_lock_key = None
        if iv.candidate and iv.candidate.stage == CandidateStage.SCHEDULED:
            iv.candidate.stage = CandidateStage.COMPLETED
    if payload.notes is not None:
        iv.notes = payload.notes
    db.commit()
    return serialize_interview(_load_interview_or_404(db, interview_id))


@router.get("/{interview_id}/ics")
def download_interview_ics(
    interview_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    iv = _load_interview_or_404(db, interview_id)
    _assert_can_access_interview(current_user, iv)
    method = "CANCEL" if iv.status == InterviewStatus.CANCELLED else "REQUEST"
    ics_bytes = build_interview_ics(iv, method=method)
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="interview_{iv.id}.ics"',
        },
    )
