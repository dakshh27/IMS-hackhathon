"""Interviewer availability management and bookable slot endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Availability, InterviewSlot, Interviewer, SlotStatus, User, UserRole
from app.schemas.availability import (
    AvailabilityCreate,
    AvailabilityOut,
    AvailabilityUpdate,
    BlockSlotRequest,
    SlotGenerateRequest,
    SlotOut,
)
from app.security.dependencies import require_roles
from app.services.availability_service import (
    DAY_NAMES,
    create_availability,
    delete_availability,
    generate_slots_for_interviewer,
    update_availability,
)
from app.services.panel_service import block_interviewer_time
from app.utils.timezone import format_ist_iso, utc_now, utc_to_ist

router = APIRouter(prefix="/api/availability", tags=["Availability"])


def _resolve_target_interviewer_id(
    db: Session, current_user: User, requested_interviewer_id: Optional[int]
) -> int:
    if current_user.role == UserRole.INTERVIEWER:
        if not current_user.interviewer_profile:
            raise HTTPException(status_code=404, detail="Interviewer profile not found")
        if (
            requested_interviewer_id is not None
            and requested_interviewer_id != current_user.interviewer_profile.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Interviewers can only access their own availability",
            )
        return current_user.interviewer_profile.id

    if requested_interviewer_id is not None:
        iv = db.get(Interviewer, requested_interviewer_id)
        if not iv:
            raise HTTPException(status_code=404, detail="Interviewer not found")
        return iv.id

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="interviewer_id query parameter is required for non-interviewer roles",
    )


def _serialize_availability(db: Session, avail: Availability) -> AvailabilityOut:
    slot_count = db.execute(
        select(func.count(InterviewSlot.id)).where(
            InterviewSlot.availability_id == avail.id,
            InterviewSlot.start_at_utc >= utc_now(),
        )
    ).scalar_one()
    return AvailabilityOut(
        id=avail.id,
        interviewer_id=avail.interviewer_id,
        availability_type=avail.availability_type,
        specific_date=avail.specific_date,
        day_of_week=avail.day_of_week,
        day_name=DAY_NAMES[avail.day_of_week] if avail.day_of_week is not None else None,
        start_time=avail.start_time,
        end_time=avail.end_time,
        duration_minutes=avail.duration_minutes,
        buffer_minutes=avail.buffer_minutes,
        effective_from=avail.effective_from,
        effective_until=avail.effective_until,
        is_active=avail.is_active,
        slot_count=slot_count,
        created_at_ist=format_ist_iso(avail.created_at),
    )


def _serialize_slot(slot: InterviewSlot) -> SlotOut:
    start_ist = utc_to_ist(slot.start_at_utc)
    end_ist = utc_to_ist(slot.end_at_utc)
    return SlotOut(
        id=slot.id,
        interviewer_id=slot.interviewer_id,
        interviewer_name=(
            slot.interviewer.user.full_name
            if slot.interviewer and slot.interviewer.user
            else None
        ),
        availability_id=slot.availability_id,
        start_at_utc=slot.start_at_utc,
        end_at_utc=slot.end_at_utc,
        start_at_ist=start_ist.isoformat() if start_ist else "",
        end_at_ist=end_ist.isoformat() if end_ist else "",
        date_ist=start_ist.strftime("%Y-%m-%d") if start_ist else "",
        time_range_ist=(
            f"{start_ist.strftime('%I:%M %p')} – {end_ist.strftime('%I:%M %p')} IST"
            if start_ist and end_ist
            else ""
        ),
        duration_minutes=slot.duration_minutes,
        status=slot.status,
        block_reason=slot.block_reason,
    )


@router.get("", response_model=list[AvailabilityOut])
def list_availability(
    interviewer_id: Optional[int] = Query(default=None),
    current_user: User = Depends(
        require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER, UserRole.HIRING_MANAGER)
    ),
    db: Session = Depends(get_db),
):
    target_id = _resolve_target_interviewer_id(db, current_user, interviewer_id)
    rows = (
        db.execute(
            select(Availability)
            .where(Availability.interviewer_id == target_id)
            .order_by(Availability.availability_type, Availability.specific_date, Availability.day_of_week, Availability.start_time)
        )
        .scalars()
        .all()
    )
    return [_serialize_availability(db, r) for r in rows]


@router.post("", response_model=AvailabilityOut, status_code=status.HTTP_201_CREATED)
def add_availability(
    payload: AvailabilityCreate,
    interviewer_id: Optional[int] = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    target_id = _resolve_target_interviewer_id(db, current_user, interviewer_id)
    avail, _ = create_availability(db, target_id, payload)
    return _serialize_availability(db, avail)


@router.put("/{availability_id}", response_model=AvailabilityOut)
def edit_availability(
    availability_id: int,
    payload: AvailabilityUpdate,
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    avail = db.get(Availability, availability_id)
    if not avail:
        raise HTTPException(status_code=404, detail="Availability block not found")
    if current_user.role == UserRole.INTERVIEWER:
        if (
            not current_user.interviewer_profile
            or avail.interviewer_id != current_user.interviewer_profile.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot edit another interviewer's availability",
            )
    updated, _ = update_availability(db, avail, payload)
    return _serialize_availability(db, updated)


@router.delete("/{availability_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_availability(
    availability_id: int,
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    avail = db.get(Availability, availability_id)
    if not avail:
        raise HTTPException(status_code=404, detail="Availability block not found")
    if current_user.role == UserRole.INTERVIEWER:
        if (
            not current_user.interviewer_profile
            or avail.interviewer_id != current_user.interviewer_profile.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot delete another interviewer's availability",
            )
    delete_availability(db, avail)


@router.get("/slots", response_model=list[SlotOut])
def list_slots(
    interviewer_id: Optional[int] = Query(default=None),
    status_filter: Optional[SlotStatus] = Query(default=None, alias="status"),
    include_past: bool = Query(default=False),
    current_user: User = Depends(
        require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER, UserRole.HIRING_MANAGER)
    ),
    db: Session = Depends(get_db),
):
    stmt = select(InterviewSlot).options(
        joinedload(InterviewSlot.interviewer).joinedload(Interviewer.user)
    )
    if current_user.role == UserRole.INTERVIEWER:
        if not current_user.interviewer_profile:
            raise HTTPException(status_code=404, detail="Interviewer profile not found")
        stmt = stmt.where(InterviewSlot.interviewer_id == current_user.interviewer_profile.id)
    elif interviewer_id is not None:
        stmt = stmt.where(InterviewSlot.interviewer_id == interviewer_id)

    if status_filter is not None:
        stmt = stmt.where(InterviewSlot.status == status_filter)
    if not include_past:
        stmt = stmt.where(InterviewSlot.start_at_utc >= utc_now())

    slots = db.execute(stmt.order_by(InterviewSlot.start_at_utc)).unique().scalars().all()
    return [_serialize_slot(s) for s in slots]


@router.post("/generate-slots", response_model=list[SlotOut])
def regenerate_slots(
    payload: SlotGenerateRequest,
    interviewer_id: Optional[int] = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    target_id = _resolve_target_interviewer_id(db, current_user, interviewer_id)
    created = generate_slots_for_interviewer(db, target_id, days_ahead=payload.days_ahead)
    loaded = (
        db.execute(
            select(InterviewSlot)
            .options(joinedload(InterviewSlot.interviewer).joinedload(Interviewer.user))
            .where(InterviewSlot.id.in_([s.id for s in created]))
            .order_by(InterviewSlot.start_at_utc)
        )
        .unique()
        .scalars()
        .all()
        if created
        else []
    )
    return [_serialize_slot(s) for s in loaded]


@router.post("/block", response_model=SlotOut)
def block_slot_or_time(
    payload: BlockSlotRequest,
    interviewer_id: Optional[int] = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER, UserRole.RECRUITER)),
    db: Session = Depends(get_db),
):
    """Mark an interviewer's slot or time window as blocked/unavailable."""
    target_id = _resolve_target_interviewer_id(db, current_user, interviewer_id)
    blocked = block_interviewer_time(
        db=db,
        interviewer_id=target_id,
        slot_id=payload.slot_id,
        start_at_utc=payload.start_at_utc,
        end_at_utc=payload.end_at_utc,
        reason=payload.reason,
    )
    loaded = (
        db.execute(
            select(InterviewSlot)
            .options(joinedload(InterviewSlot.interviewer).joinedload(Interviewer.user))
            .where(InterviewSlot.id == blocked.id)
        )
        .unique()
        .scalar_one()
    )
    return _serialize_slot(loaded)
