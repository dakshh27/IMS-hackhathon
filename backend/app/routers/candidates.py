"""Candidate, job role, interviewer directory, and booking token management endpoints."""

from datetime import timedelta
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import (
    BookingToken,
    Candidate,
    CandidateStage,
    InterviewSlot,
    Interviewer,
    JobRole,
    Recruiter,
    SlotStatus,
    User,
    UserRole,
)
from app.schemas.recruitment import (
    BookingTokenCreate,
    BookingTokenOut,
    CandidateCreate,
    CandidateOut,
    CandidateUpdate,
    InterviewerSummaryOut,
    JobRoleCreate,
    JobRoleOut,
)
from app.security.dependencies import require_roles
from app.security.password import hash_password
from app.services.email_service import send_booking_invitation_email
from app.utils.timezone import format_ist_iso, utc_now

router = APIRouter(prefix="/api", tags=["Recruitment & Candidates"])


def _serialize_candidate(c: Candidate) -> CandidateOut:
    settings = get_settings()
    latest_token = None
    if c.booking_tokens:
        active_tokens = sorted(c.booking_tokens, key=lambda t: t.created_at, reverse=True)
        latest_token = next((t for t in active_tokens if not t.is_revoked), active_tokens[0])

    return CandidateOut(
        id=c.id,
        user_id=c.user_id,
        full_name=c.full_name,
        email=c.email,
        phone=c.phone,
        job_role_id=c.job_role_id,
        job_role_title=c.job_role.title if c.job_role else None,
        department=c.job_role.department if c.job_role else None,
        recruiter_id=c.recruiter_id,
        recruiter_name=c.recruiter.user.full_name if c.recruiter and c.recruiter.user else None,
        assigned_interviewer_id=c.assigned_interviewer_id,
        assigned_interviewer_name=(
            c.assigned_interviewer.user.full_name
            if c.assigned_interviewer and c.assigned_interviewer.user
            else None
        ),
        resume_url=c.resume_url,
        notes=c.notes,
        stage=c.stage,
        is_archived=c.is_archived,
        latest_booking_token=latest_token.token if latest_token else None,
        latest_booking_url=(
            f"{settings.BASE_URL.rstrip('/')}/book/{latest_token.token}" if latest_token else None
        ),
        created_at_ist=format_ist_iso(c.created_at),
    )


def _serialize_booking_token(bt: BookingToken) -> BookingTokenOut:
    settings = get_settings()
    return BookingTokenOut(
        id=bt.id,
        token=bt.token,
        booking_url=f"{settings.BASE_URL.rstrip('/')}/book/{bt.token}",
        candidate_id=bt.candidate_id,
        candidate_name=bt.candidate.full_name if bt.candidate else None,
        interviewer_id=bt.interviewer_id,
        interviewer_name=(
            bt.interviewer.user.full_name if bt.interviewer and bt.interviewer.user else None
        ),
        panel_interviewer_ids=bt.panel_interviewer_ids or [],
        job_role_id=bt.job_role_id,
        job_role_title=bt.job_role.title if bt.job_role else None,
        interview_type=bt.interview_type,
        duration_minutes=bt.duration_minutes,
        interview_id=bt.interview_id,
        is_used=bt.is_used,
        is_revoked=bt.is_revoked,
        expires_at_utc=bt.expires_at_utc,
        expires_at_ist=format_ist_iso(bt.expires_at_utc) or "",
        created_at_ist=format_ist_iso(bt.created_at) or "",
    )


@router.get("/job-roles", response_model=list[JobRoleOut])
def list_job_roles(
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    roles = (
        db.execute(
            select(JobRole)
            .options(joinedload(JobRole.hiring_manager))
            .where(JobRole.is_active.is_(True))
            .order_by(JobRole.id)
        )
        .unique()
        .scalars()
        .all()
    )
    return [
        JobRoleOut(
            id=r.id,
            title=r.title,
            department=r.department,
            level=r.level,
            description=r.description,
            hiring_manager_id=r.hiring_manager_id,
            hiring_manager_name=r.hiring_manager.full_name if r.hiring_manager else None,
            is_active=r.is_active,
        )
        for r in roles
    ]


@router.post("/job-roles", response_model=JobRoleOut, status_code=status.HTTP_201_CREATED)
def create_job_role(
    payload: JobRoleCreate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    role = JobRole(
        title=payload.title.strip(),
        department=payload.department.strip(),
        level=payload.level.strip(),
        description=payload.description,
        hiring_manager_id=payload.hiring_manager_id,
        is_active=True,
    )
    db.add(role)
    db.commit()
    db.refresh(role)
    return JobRoleOut(
        id=role.id,
        title=role.title,
        department=role.department,
        level=role.level,
        description=role.description,
        hiring_manager_id=role.hiring_manager_id,
        hiring_manager_name=role.hiring_manager.full_name if role.hiring_manager else None,
        is_active=role.is_active,
    )


@router.get("/interviewers", response_model=list[InterviewerSummaryOut])
def list_interviewers(
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    now = utc_now()
    interviewers = (
        db.execute(
            select(Interviewer).options(joinedload(Interviewer.user)).order_by(Interviewer.id)
        )
        .unique()
        .scalars()
        .all()
    )
    counts = dict(
        db.execute(
            select(InterviewSlot.interviewer_id, func.count(InterviewSlot.id))
            .where(
                InterviewSlot.status == SlotStatus.AVAILABLE,
                InterviewSlot.start_at_utc > now,
            )
            .group_by(InterviewSlot.interviewer_id)
        ).all()
    )
    return [
        InterviewerSummaryOut(
            id=iv.id,
            user_id=iv.user_id,
            full_name=iv.user.full_name if iv.user else "",
            email=iv.user.email if iv.user else "",
            department=iv.department,
            title=iv.title,
            skills=iv.skills or [],
            meeting_link=iv.meeting_link,
            default_duration_minutes=iv.default_duration_minutes,
            is_accepting_interviews=iv.is_accepting_interviews,
            available_slot_count=counts.get(iv.id, 0),
        )
        for iv in interviewers
    ]


@router.get("/recruiters")
def list_recruiters(
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    recs = (
        db.execute(select(Recruiter).options(joinedload(Recruiter.user)).order_by(Recruiter.id))
        .unique()
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "full_name": r.user.full_name if r.user else "",
            "email": r.user.email if r.user else "",
            "department": r.department,
            "title": r.title,
        }
        for r in recs
    ]


@router.get("/candidates", response_model=list[CandidateOut])
def list_candidates(
    search: Optional[str] = Query(default=None),
    job_role_id: Optional[int] = Query(default=None),
    stage: Optional[CandidateStage] = Query(default=None),
    include_archived: bool = Query(default=False),
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Candidate)
        .options(
            joinedload(Candidate.job_role),
            joinedload(Candidate.recruiter).joinedload(Recruiter.user),
            joinedload(Candidate.assigned_interviewer).joinedload(Interviewer.user),
            joinedload(Candidate.booking_tokens),
        )
        .order_by(Candidate.created_at.desc())
    )
    if not include_archived:
        stmt = stmt.where(Candidate.is_archived.is_(False))
    if job_role_id is not None:
        stmt = stmt.where(Candidate.job_role_id == job_role_id)
    if stage is not None:
        stmt = stmt.where(Candidate.stage == stage)

    candidates = db.execute(stmt).unique().scalars().all()
    if search:
        q = search.strip().lower()
        candidates = [
            c
            for c in candidates
            if q in c.full_name.lower()
            or q in c.email.lower()
            or (c.job_role and q in c.job_role.title.lower())
        ]
    return [_serialize_candidate(c) for c in candidates]


@router.post("/candidates", response_model=CandidateOut, status_code=status.HTTP_201_CREATED)
def create_candidate(
    payload: CandidateCreate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    email_norm = payload.email.lower().strip()
    existing_cand = db.execute(
        select(Candidate).where(Candidate.email == email_norm)
    ).scalar_one_or_none()
    if existing_cand:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A candidate with email '{email_norm}' already exists",
        )

    role = db.get(JobRole, payload.job_role_id)
    if not role:
        raise HTTPException(status_code=404, detail="Job role not found")

    recruiter_id = payload.recruiter_id or (
        current_user.recruiter_profile.id if current_user.recruiter_profile else None
    )
    if not recruiter_id or not db.get(Recruiter, recruiter_id):
        raise HTTPException(status_code=400, detail="Valid recruiter_id is required")

    if payload.assigned_interviewer_id and not db.get(
        Interviewer, payload.assigned_interviewer_id
    ):
        raise HTTPException(status_code=404, detail="Assigned interviewer not found")

    # Create or link candidate portal user account
    existing_user = db.execute(select(User).where(User.email == email_norm)).scalar_one_or_none()
    if existing_user and existing_user.role != UserRole.CANDIDATE:
        raise HTTPException(
            status_code=409,
            detail="Email belongs to a staff user account",
        )

    if existing_user:
        cand_user = existing_user
    else:
        cand_user = User(
            email=email_norm,
            full_name=payload.full_name.strip(),
            password_hash=hash_password(payload.portal_password or "Candidate@123"),
            role=UserRole.CANDIDATE,
            is_active=True,
            timezone="Asia/Kolkata",
        )
        db.add(cand_user)
        db.flush()

    candidate = Candidate(
        user_id=cand_user.id,
        full_name=payload.full_name.strip(),
        email=email_norm,
        phone=payload.phone,
        job_role_id=payload.job_role_id,
        recruiter_id=recruiter_id,
        assigned_interviewer_id=payload.assigned_interviewer_id,
        resume_url=payload.resume_url,
        notes=payload.notes,
        stage=payload.stage,
        is_archived=False,
    )
    db.add(candidate)
    db.commit()

    loaded = (
        db.execute(
            select(Candidate)
            .options(
                joinedload(Candidate.job_role),
                joinedload(Candidate.recruiter).joinedload(Recruiter.user),
                joinedload(Candidate.assigned_interviewer).joinedload(Interviewer.user),
                joinedload(Candidate.booking_tokens),
            )
            .where(Candidate.id == candidate.id)
        )
        .unique()
        .scalar_one()
    )
    return _serialize_candidate(loaded)


@router.put("/candidates/{candidate_id}", response_model=CandidateOut)
def update_candidate(
    candidate_id: int,
    payload: CandidateUpdate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    candidate = db.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    if payload.email is not None:
        new_email = payload.email.lower().strip()
        dup = db.execute(
            select(Candidate).where(Candidate.email == new_email, Candidate.id != candidate_id)
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail="Email already used by another candidate")
        candidate.email = new_email
        if candidate.user:
            candidate.user.email = new_email

    if payload.full_name is not None:
        candidate.full_name = payload.full_name.strip()
        if candidate.user:
            candidate.user.full_name = payload.full_name.strip()
    if payload.phone is not None:
        candidate.phone = payload.phone
    if payload.job_role_id is not None:
        if not db.get(JobRole, payload.job_role_id):
            raise HTTPException(status_code=404, detail="Job role not found")
        candidate.job_role_id = payload.job_role_id
    if payload.recruiter_id is not None:
        if not db.get(Recruiter, payload.recruiter_id):
            raise HTTPException(status_code=404, detail="Recruiter not found")
        candidate.recruiter_id = payload.recruiter_id
    if payload.assigned_interviewer_id is not None:
        if not db.get(Interviewer, payload.assigned_interviewer_id):
            raise HTTPException(status_code=404, detail="Interviewer not found")
        candidate.assigned_interviewer_id = payload.assigned_interviewer_id
    if payload.resume_url is not None:
        candidate.resume_url = payload.resume_url
    if payload.notes is not None:
        candidate.notes = payload.notes
    if payload.stage is not None:
        candidate.stage = payload.stage
    if payload.is_archived is not None:
        candidate.is_archived = payload.is_archived
        if payload.is_archived:
            candidate.stage = CandidateStage.ARCHIVED

    db.commit()

    loaded = (
        db.execute(
            select(Candidate)
            .options(
                joinedload(Candidate.job_role),
                joinedload(Candidate.recruiter).joinedload(Recruiter.user),
                joinedload(Candidate.assigned_interviewer).joinedload(Interviewer.user),
                joinedload(Candidate.booking_tokens),
            )
            .where(Candidate.id == candidate.id)
        )
        .unique()
        .scalar_one()
    )
    return _serialize_candidate(loaded)


@router.delete("/candidates/{candidate_id}")
def delete_or_archive_candidate(
    candidate_id: int,
    permanent: bool = Query(default=False),
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    candidate = db.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    if permanent:
        now = utc_now()
        for iv in list(candidate.interviews):
            if iv.slot_id and iv.slot and iv.slot.start_at_utc > now:
                iv.slot.status = SlotStatus.AVAILABLE
                iv.slot.version += 1
        for bt in list(candidate.booking_tokens):
            bt.interview_id = None
        db.flush()
        user_to_del = candidate.user
        db.delete(candidate)
        if user_to_del:
            db.delete(user_to_del)
        db.commit()
        return {"message": "Candidate permanently deleted", "id": candidate_id}

    candidate.is_archived = True
    candidate.stage = CandidateStage.ARCHIVED
    db.commit()
    return {"message": "Candidate archived", "id": candidate_id}


@router.post(
    "/candidates/{candidate_id}/booking-token",
    response_model=BookingTokenOut,
    status_code=status.HTTP_201_CREATED,
)
def generate_booking_token(
    candidate_id: int,
    payload: BookingTokenCreate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    candidate = db.get(Candidate, candidate_id)
    if not candidate or candidate.is_archived:
        raise HTTPException(status_code=404, detail="Active candidate not found")

    interviewer_id = payload.interviewer_id or candidate.assigned_interviewer_id
    if not interviewer_id:
        raise HTTPException(
            status_code=400,
            detail="Assign an interviewer first or specify interviewer_id",
        )
    interviewer = db.get(Interviewer, interviewer_id)
    if not interviewer:
        raise HTTPException(status_code=404, detail="Interviewer not found")

    for pid in payload.panel_interviewer_ids:
        if not db.get(Interviewer, pid):
            raise HTTPException(status_code=404, detail=f"Panel interviewer {pid} not found")

    job_role_id = payload.job_role_id or candidate.job_role_id
    if not db.get(JobRole, job_role_id):
        raise HTTPException(status_code=404, detail="Job role not found")

    token_str = secrets.token_urlsafe(24)
    bt = BookingToken(
        token=token_str,
        candidate_id=candidate.id,
        interviewer_id=interviewer_id,
        panel_interviewer_ids=[
            pid for pid in payload.panel_interviewer_ids if pid != interviewer_id
        ],
        job_role_id=job_role_id,
        interview_type=payload.interview_type,
        duration_minutes=payload.duration_minutes,
        expires_at_utc=utc_now() + timedelta(days=payload.expires_in_days),
    )
    db.add(bt)
    if candidate.stage == CandidateStage.NEW:
        candidate.stage = CandidateStage.INVITED
    db.commit()

    loaded = (
        db.execute(
            select(BookingToken)
            .options(
                joinedload(BookingToken.candidate),
                joinedload(BookingToken.interviewer).joinedload(Interviewer.user),
                joinedload(BookingToken.job_role),
            )
            .where(BookingToken.id == bt.id)
        )
        .unique()
        .scalar_one()
    )
    send_booking_invitation_email(db, loaded)
    return _serialize_booking_token(loaded)


@router.get("/candidates/{candidate_id}/booking-tokens", response_model=list[BookingTokenOut])
def list_candidate_booking_tokens(
    candidate_id: int,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER)),
    db: Session = Depends(get_db),
):
    tokens = (
        db.execute(
            select(BookingToken)
            .options(
                joinedload(BookingToken.candidate),
                joinedload(BookingToken.interviewer).joinedload(Interviewer.user),
                joinedload(BookingToken.job_role),
            )
            .where(BookingToken.candidate_id == candidate_id)
            .order_by(BookingToken.created_at.desc())
        )
        .unique()
        .scalars()
        .all()
    )
    return [_serialize_booking_token(t) for t in tokens]
