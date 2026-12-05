"""Candidate self-service booking endpoints (token-scoped) and candidate portal."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import (
    BookingToken,
    Candidate,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    Interviewer,
    Recruiter,
    SlotStatus,
    User,
    UserRole,
)
from app.schemas.booking import (
    CancelBookingRequest,
    ConfirmBookingRequest,
    InterviewOut,
    PublicBookingContextOut,
    PublicSlotOut,
    RescheduleBookingRequest,
)
from app.security.dependencies import require_roles
from app.services.booking_service import (
    _check_interviewer_overlap,
    book_slot_with_token,
    cancel_interview,
    reschedule_interview,
)
from app.services.calendar_service import build_interview_ics
from app.services.dashboard_service import serialize_interview
from app.services.panel_service import compute_common_slots
from app.utils.timezone import format_ist_iso, utc_now, utc_to_ist

router = APIRouter(prefix="/api", tags=["Self-Service Booking"])


def _mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def _load_token_context(db: Session, token_str: str) -> BookingToken:
    bt = (
        db.execute(
            select(BookingToken)
            .options(
                joinedload(BookingToken.candidate),
                joinedload(BookingToken.interviewer).joinedload(Interviewer.user),
                joinedload(BookingToken.job_role),
                joinedload(BookingToken.interview)
                .joinedload(Interview.candidate),
                joinedload(BookingToken.interview)
                .joinedload(Interview.job_role),
                joinedload(BookingToken.interview)
                .joinedload(Interview.recruiter)
                .joinedload(Recruiter.user),
                joinedload(BookingToken.interview)
                .joinedload(Interview.primary_interviewer)
                .joinedload(Interviewer.user),
                joinedload(BookingToken.interview)
                .joinedload(Interview.participants)
                .joinedload(InterviewParticipant.interviewer)
                .joinedload(Interviewer.user),
                joinedload(BookingToken.interview).joinedload(Interview.feedbacks),
                joinedload(BookingToken.interview).joinedload(Interview.rescheduling_history),
            )
            .where(BookingToken.token == token_str)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not bt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking link not found")
    return bt


def _get_available_slots_for_token(db: Session, bt: BookingToken) -> list[PublicSlotOut]:
    now = utc_now()
    panel_ids = list(dict.fromkeys([bt.interviewer_id, *(bt.panel_interviewer_ids or [])]))

    # Multi-interviewer panel: strictly intersect availability of ALL panel interviewers
    if len(panel_ids) > 1:
        common = compute_common_slots(
            db=db,
            interviewer_ids=panel_ids,
            duration_minutes=bt.duration_minutes,
            days_ahead=14,
            exclude_interview_id=bt.interview_id,
            exclude_start_utc=bt.interview.scheduled_start_utc if bt.interview else None,
        )
        return [
            PublicSlotOut(
                slot_id=c.slot_id,
                interviewer_id=bt.interviewer_id,
                interviewer_name=", ".join(c.interviewer_names),
                start_at_utc=c.start_at_utc,
                end_at_utc=c.end_at_utc,
                start_at_ist=c.start_at_ist,
                end_at_ist=c.end_at_ist,
                date_ist=c.date_ist,
                time_range_ist=c.time_range_ist,
                duration_minutes=c.duration_minutes,
                is_panel_common=True,
                panel_interviewer_names=c.interviewer_names,
            )
            for c in common
        ]

    slots = (
        db.execute(
            select(InterviewSlot)
            .options(joinedload(InterviewSlot.interviewer).joinedload(Interviewer.user))
            .where(
                InterviewSlot.interviewer_id == bt.interviewer_id,
                InterviewSlot.duration_minutes == bt.duration_minutes,
                InterviewSlot.status == SlotStatus.AVAILABLE,
                InterviewSlot.start_at_utc > now,
            )
            .order_by(InterviewSlot.start_at_utc)
        )
        .unique()
        .scalars()
        .all()
    )

    result: list[PublicSlotOut] = []
    for s in slots:
        if _check_interviewer_overlap(db, panel_ids, s.start_at_utc, s.end_at_utc):
            continue
        start_ist = utc_to_ist(s.start_at_utc)
        end_ist = utc_to_ist(s.end_at_utc)
        result.append(
            PublicSlotOut(
                slot_id=s.id,
                interviewer_id=s.interviewer_id,
                interviewer_name=(
                    s.interviewer.user.full_name
                    if s.interviewer and s.interviewer.user
                    else "Interviewer"
                ),
                start_at_utc=s.start_at_utc,
                end_at_utc=s.end_at_utc,
                start_at_ist=start_ist.isoformat() if start_ist else "",
                end_at_ist=end_ist.isoformat() if end_ist else "",
                date_ist=start_ist.strftime("%Y-%m-%d") if start_ist else "",
                time_range_ist=(
                    f"{start_ist.strftime('%I:%M %p')} – {end_ist.strftime('%I:%M %p')} IST"
                    if start_ist and end_ist
                    else ""
                ),
                duration_minutes=s.duration_minutes,
            )
        )
    return result


@router.get("/public/book/{token}", response_model=PublicBookingContextOut)
def get_public_booking_page_data(token: str, db: Session = Depends(get_db)):
    bt = _load_token_context(db, token)
    now = utc_now()
    is_expired = bt.expires_at_utc <= now
    is_booked = bt.is_used and bt.interview_id is not None

    panel_names: list[str] = []
    if bt.panel_interviewer_ids:
        panel_ivs = (
            db.execute(
                select(Interviewer)
                .options(joinedload(Interviewer.user))
                .where(Interviewer.id.in_(bt.panel_interviewer_ids))
            )
            .unique()
            .scalars()
            .all()
        )
        panel_names = [iv.user.full_name for iv in panel_ivs if iv.user]

    available_slots: list[PublicSlotOut] = []
    if not bt.is_revoked and not is_expired:
        if not is_booked or (
            bt.interview
            and bt.interview.status in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}
        ):
            available_slots = _get_available_slots_for_token(db, bt)

    return PublicBookingContextOut(
        token=bt.token,
        candidate_name=bt.candidate.full_name if bt.candidate else "",
        candidate_email_masked=_mask_email(bt.candidate.email if bt.candidate else ""),
        job_role_title=bt.job_role.title if bt.job_role else "",
        department=bt.job_role.department if bt.job_role else "",
        interviewer_name=(
            bt.interviewer.user.full_name if bt.interviewer and bt.interviewer.user else ""
        ),
        interviewer_title=bt.interviewer.title if bt.interviewer else "",
        panel_interviewers=panel_names,
        interview_type=bt.interview_type,
        duration_minutes=bt.duration_minutes,
        expires_at_ist=format_ist_iso(bt.expires_at_utc) or "",
        is_booked=is_booked,
        is_revoked=bt.is_revoked,
        is_expired=is_expired,
        interview=serialize_interview(bt.interview) if bt.interview else None,
        available_slots=available_slots,
    )


@router.post("/public/book/{token}/confirm", response_model=InterviewOut)
def confirm_public_booking(
    token: str,
    payload: ConfirmBookingRequest,
    db: Session = Depends(get_db),
):
    interview = book_slot_with_token(
        db=db,
        token_str=token,
        slot_id=payload.slot_id,
        start_at_utc=payload.start_at_utc,
        notes=payload.notes,
    )
    return serialize_interview(interview, db=db)


@router.post("/public/book/{token}/reschedule", response_model=InterviewOut)
def reschedule_via_token(
    token: str,
    payload: RescheduleBookingRequest,
    db: Session = Depends(get_db),
):
    bt = _load_token_context(db, token)
    if bt.is_revoked or bt.expires_at_utc <= utc_now():
        raise HTTPException(status_code=410, detail="Booking link is expired or revoked")
    if not bt.interview_id or not bt.interview:
        raise HTTPException(status_code=400, detail="No booked interview associated with this link")

    updated = reschedule_interview(
        db=db,
        interview_id=bt.interview_id,
        new_slot_id=payload.new_slot_id,
        new_start_at_utc=payload.new_start_at_utc,
        changed_by_user_id=bt.candidate.user_id if bt.candidate else None,
        changed_by_role="candidate",
        reason=payload.reason,
    )
    return serialize_interview(updated, db=db)


@router.post("/public/book/{token}/cancel", response_model=InterviewOut)
def cancel_via_token(
    token: str,
    payload: CancelBookingRequest,
    db: Session = Depends(get_db),
):
    bt = _load_token_context(db, token)
    if bt.is_revoked:
        raise HTTPException(status_code=410, detail="Booking link is revoked")
    if not bt.interview_id or not bt.interview:
        raise HTTPException(status_code=400, detail="No booked interview associated with this link")

    cancelled = cancel_interview(
        db=db,
        interview_id=bt.interview_id,
        reason=payload.reason or "Cancelled by candidate via self-service link",
    )
    return serialize_interview(cancelled)


@router.get("/public/book/{token}/ics")
def download_ics_via_token(token: str, db: Session = Depends(get_db)):
    bt = _load_token_context(db, token)
    if bt.is_revoked or not bt.interview_id or not bt.interview:
        raise HTTPException(status_code=404, detail="No booked interview found for this link")
    method = "CANCEL" if bt.interview.status == InterviewStatus.CANCELLED else "REQUEST"
    ics_bytes = build_interview_ics(bt.interview, method=method)
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="interview_{bt.interview.id}.ics"',
        },
    )


@router.get("/candidate/me")
def get_candidate_portal(
    current_user: User = Depends(require_roles(UserRole.CANDIDATE)),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    candidate = (
        db.execute(
            select(Candidate)
            .options(
                joinedload(Candidate.job_role),
                joinedload(Candidate.recruiter).joinedload(Recruiter.user),
                joinedload(Candidate.assigned_interviewer).joinedload(Interviewer.user),
                joinedload(Candidate.booking_tokens),
                joinedload(Candidate.interviews).joinedload(Interview.job_role),
                joinedload(Candidate.interviews)
                .joinedload(Interview.recruiter)
                .joinedload(Recruiter.user),
                joinedload(Candidate.interviews)
                .joinedload(Interview.primary_interviewer)
                .joinedload(Interviewer.user),
                joinedload(Candidate.interviews)
                .joinedload(Interview.participants)
                .joinedload(InterviewParticipant.interviewer)
                .joinedload(Interviewer.user),
                joinedload(Candidate.interviews).joinedload(Interview.feedbacks),
                joinedload(Candidate.interviews).joinedload(Interview.rescheduling_history),
            )
            .where(Candidate.user_id == current_user.id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate profile not found")

    tokens_out = [
        {
            "token": t.token,
            "booking_url": f"{settings.BASE_URL.rstrip('/')}/book/{t.token}",
            "is_used": t.is_used,
            "is_revoked": t.is_revoked,
            "interview_id": t.interview_id,
            "duration_minutes": t.duration_minutes,
            "interview_type": t.interview_type.value,
            "expires_at_ist": format_ist_iso(t.expires_at_utc),
        }
        for t in sorted(candidate.booking_tokens, key=lambda x: x.created_at, reverse=True)
        if not t.is_revoked
    ]

    interviews_out = [
        serialize_interview(iv)
        for iv in sorted(candidate.interviews, key=lambda x: x.scheduled_start_utc, reverse=True)
    ]

    return {
        "candidate": {
            "id": candidate.id,
            "full_name": candidate.full_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "stage": candidate.stage.value,
            "job_role_title": candidate.job_role.title if candidate.job_role else "",
            "department": candidate.job_role.department if candidate.job_role else "",
            "recruiter_name": (
                candidate.recruiter.user.full_name
                if candidate.recruiter and candidate.recruiter.user
                else ""
            ),
        },
        "booking_links": tokens_out,
        "interviews": interviews_out,
    }
