"""Panel interview scheduling, common-slot calculation, conflict handling, and rescheduling endpoints."""

from datetime import timedelta
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import (
    BookingToken,
    Candidate,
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
    CommonSlotOut,
    InterviewOut,
    MarkPanelUnavailableRequest,
    PanelBookDirectRequest,
    PanelCreateInviteRequest,
    PanelInterviewStatusOut,
    PanelRescheduleRequest,
)
from app.schemas.recruitment import BookingTokenOut
from app.security.dependencies import require_roles
from app.services.booking_service import (
    book_slot_direct,
    reschedule_interview,
)
from app.services.dashboard_service import serialize_interview
from app.services.email_service import send_booking_invitation_email
from app.services.panel_service import (
    block_interviewer_time,
    compute_common_slots,
    evaluate_panel_interview_conflicts,
    setup_panel_demo_scenario,
)
from app.utils.timezone import format_ist_iso, utc_now

router = APIRouter(prefix="/api/panel-interviews", tags=["Panel Interviews"])


def _load_panel_interview(db: Session, interview_id: int) -> Interview:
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
                joinedload(Interview.participants).joinedload(InterviewParticipant.slot),
                joinedload(Interview.feedbacks),
                joinedload(Interview.rescheduling_history),
            )
            .where(Interview.id == interview_id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not iv:
        raise HTTPException(status_code=404, detail="Panel interview not found")
    return iv


@router.get("/common-slots", response_model=list[CommonSlotOut])
def get_common_slots_for_panel(
    interviewer_ids: str = Query(..., description="Comma-separated interviewer IDs, e.g. 1,2,5"),
    duration_minutes: int = Query(default=60),
    days_ahead: int = Query(default=14, ge=1, le=60),
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    try:
        parsed_ids = [int(x.strip()) for x in interviewer_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=422, detail="interviewer_ids must be comma-separated integers")

    unique_ids = list(dict.fromkeys(parsed_ids))
    if len(unique_ids) < 2:
        raise HTTPException(status_code=422, detail="Select at least 2 interviewers for a panel")

    return compute_common_slots(
        db=db,
        interviewer_ids=unique_ids,
        duration_minutes=duration_minutes,
        days_ahead=days_ahead,
    )


@router.post("/invite", response_model=BookingTokenOut, status_code=status.HTTP_201_CREATED)
def create_panel_booking_invite(
    payload: PanelCreateInviteRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    if payload.duration_minutes not in {30, 45, 60}:
        raise HTTPException(status_code=422, detail="duration_minutes must be 30, 45, or 60")

    unique_ivs = list(dict.fromkeys(payload.interviewer_ids))
    if len(unique_ivs) < 2:
        raise HTTPException(status_code=422, detail="Select at least 2 unique interviewers")

    candidate = db.get(Candidate, payload.candidate_id)
    if not candidate or candidate.is_archived:
        raise HTTPException(status_code=404, detail="Active candidate not found")

    primary_id = unique_ivs[0]
    panel_extra = unique_ivs[1:]

    # Validate interviewers exist
    ivs = db.execute(select(Interviewer).where(Interviewer.id.in_(unique_ivs))).scalars().all()
    if len(ivs) != len(unique_ivs):
        raise HTTPException(status_code=404, detail="One or more interviewers not found")

    bt = BookingToken(
        token=secrets.token_urlsafe(24),
        candidate_id=candidate.id,
        interviewer_id=primary_id,
        panel_interviewer_ids=panel_extra,
        job_role_id=candidate.job_role_id,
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

    settings = get_settings()
    return BookingTokenOut(
        id=loaded.id,
        token=loaded.token,
        booking_url=f"{settings.BASE_URL.rstrip('/')}/book/{loaded.token}",
        candidate_id=loaded.candidate_id,
        candidate_name=loaded.candidate.full_name if loaded.candidate else None,
        interviewer_id=loaded.interviewer_id,
        interviewer_name=(
            loaded.interviewer.user.full_name
            if loaded.interviewer and loaded.interviewer.user
            else None
        ),
        panel_interviewer_ids=loaded.panel_interviewer_ids or [],
        job_role_id=loaded.job_role_id,
        job_role_title=loaded.job_role.title if loaded.job_role else None,
        interview_type=loaded.interview_type,
        duration_minutes=loaded.duration_minutes,
        interview_id=loaded.interview_id,
        is_used=loaded.is_used,
        is_revoked=loaded.is_revoked,
        expires_at_utc=loaded.expires_at_utc,
        expires_at_ist=format_ist_iso(loaded.expires_at_utc) or "",
        created_at_ist=format_ist_iso(loaded.created_at) or "",
    )


@router.post("/book", response_model=InterviewOut, status_code=status.HTTP_201_CREATED)
def book_panel_interview_direct(
    payload: PanelBookDirectRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    if payload.duration_minutes not in {30, 45, 60}:
        raise HTTPException(status_code=422, detail="duration_minutes must be 30, 45, or 60")
    unique_ivs = list(dict.fromkeys(payload.interviewer_ids))
    if len(unique_ivs) < 2:
        raise HTTPException(status_code=422, detail="Panel interview requires at least 2 unique interviewers")

    iv = book_slot_direct(
        db=db,
        candidate_id=payload.candidate_id,
        slot_id=None,
        start_at_utc=payload.start_at_utc,
        panel_interviewer_ids=unique_ivs,
        duration_minutes=payload.duration_minutes,
        interview_type=payload.interview_type,
        notes=payload.notes,
    )
    return serialize_interview(iv, db=db)


@router.get("", response_model=list[InterviewOut])
def list_panel_interviews(
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    interviews = (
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
                joinedload(Interview.participants).joinedload(InterviewParticipant.slot),
                joinedload(Interview.feedbacks),
                joinedload(Interview.rescheduling_history),
            )
            .order_by(Interview.scheduled_start_utc.desc())
        )
        .unique()
        .scalars()
        .all()
    )
    panel_list = [i for i in interviews if len(i.participants) > 1]
    if current_user.role == UserRole.INTERVIEWER:
        iv_id = current_user.interviewer_profile.id if current_user.interviewer_profile else -1
        panel_list = [
            i for i in panel_list if any(p.interviewer_id == iv_id for p in i.participants)
        ]
    return [serialize_interview(i, db=db) for i in panel_list]


@router.post("/demo-setup")
def reset_or_setup_panel_demo(
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    """Prepare or reset a repeatable 3-interviewer 60-minute panel demo scenario for Rahul Sharma."""
    return setup_panel_demo_scenario(db)


@router.get("/{interview_id}/status", response_model=PanelInterviewStatusOut)
def get_panel_interview_status(
    interview_id: int,
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    iv = _load_panel_interview(db, interview_id)
    return evaluate_panel_interview_conflicts(db, iv)


@router.get("/{interview_id}/common-slots", response_model=list[CommonSlotOut])
def get_reschedule_common_slots(
    interview_id: int,
    days_ahead: int = Query(default=14, ge=1, le=60),
    current_user: User = Depends(
        require_roles(UserRole.RECRUITER, UserRole.HIRING_MANAGER, UserRole.INTERVIEWER)
    ),
    db: Session = Depends(get_db),
):
    iv = _load_panel_interview(db, interview_id)
    participant_ids = [p.interviewer_id for p in iv.participants] or [iv.primary_interviewer_id]
    return compute_common_slots(
        db=db,
        interviewer_ids=participant_ids,
        duration_minutes=iv.duration_minutes,
        days_ahead=days_ahead,
        exclude_interview_id=iv.id,
        exclude_start_utc=iv.scheduled_start_utc,
    )


@router.post("/{interview_id}/mark-unavailable", response_model=PanelInterviewStatusOut)
def mark_panel_interviewer_unavailable(
    interview_id: int,
    payload: MarkPanelUnavailableRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.INTERVIEWER)),
    db: Session = Depends(get_db),
):
    iv = _load_panel_interview(db, interview_id)
    if iv.status not in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}:
        raise HTTPException(status_code=400, detail="Only active interviews can be marked unavailable")

    if current_user.role == UserRole.INTERVIEWER:
        if (
            not current_user.interviewer_profile
            or current_user.interviewer_profile.id != payload.interviewer_id
        ):
            raise HTTPException(
                status_code=403,
                detail="Interviewers can only mark themselves unavailable",
            )

    participant = next(
        (p for p in iv.participants if p.interviewer_id == payload.interviewer_id), None
    )
    if not participant:
        raise HTTPException(status_code=404, detail="Interviewer is not part of this panel")

    block_interviewer_time(
        db=db,
        interviewer_id=payload.interviewer_id,
        slot_id=participant.slot_id,
        start_at_utc=iv.scheduled_start_utc,
        end_at_utc=iv.scheduled_end_utc,
        reason=payload.reason,
    )
    db.expire_all()
    refreshed = _load_panel_interview(db, interview_id)
    return evaluate_panel_interview_conflicts(db, refreshed)


@router.post("/{interview_id}/reschedule", response_model=InterviewOut)
def reschedule_panel_interview_endpoint(
    interview_id: int,
    payload: PanelRescheduleRequest,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.INTERVIEWER)),
    db: Session = Depends(get_db),
):
    iv = _load_panel_interview(db, interview_id)
    if current_user.role == UserRole.INTERVIEWER:
        if not current_user.interviewer_profile or not any(
            p.interviewer_id == current_user.interviewer_profile.id for p in iv.participants
        ):
            raise HTTPException(status_code=403, detail="Not a participant of this panel")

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
