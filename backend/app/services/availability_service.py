"""Availability management, overlap validation, and bookable slot generation."""

from datetime import date, datetime, time, timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, select
from sqlalchemy.orm import Session

from app.models import Availability, AvailabilityType, InterviewSlot, SlotStatus
from app.schemas.availability import AvailabilityCreate, AvailabilityUpdate
from app.utils.timezone import ist_date_time_to_utc, ist_today, utc_now

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _times_overlap(s1: time, e1: time, s2: time, e2: time) -> bool:
    return s1 < e2 and s2 < e1


def _dates_overlap(
    start1: date | None, end1: date | None, start2: date | None, end2: date | None
) -> bool:
    s1 = start1 or date.min
    e1 = end1 or date.max
    s2 = start2 or date.min
    e2 = end2 or date.max
    return s1 <= e2 and s2 <= e1


def _validate_no_availability_overlap(
    db: Session,
    interviewer_id: int,
    availability_type: AvailabilityType,
    specific_date: date | None,
    day_of_week: int | None,
    start_time: time,
    end_time: time,
    effective_from: date | None,
    effective_until: date | None,
    exclude_id: int | None = None,
) -> None:
    query = select(Availability).where(
        Availability.interviewer_id == interviewer_id,
        Availability.is_active.is_(True),
    )
    if exclude_id is not None:
        query = query.where(Availability.id != exclude_id)

    existing_list = db.execute(query).scalars().all()

    for existing in existing_list:
        if not _times_overlap(start_time, end_time, existing.start_time, existing.end_time):
            continue

        if availability_type == AvailabilityType.ONE_TIME and specific_date is not None:
            if (
                existing.availability_type == AvailabilityType.ONE_TIME
                and existing.specific_date == specific_date
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Overlaps with existing one-time availability on {specific_date} ({existing.start_time.strftime('%H:%M')}-{existing.end_time.strftime('%H:%M')} IST)",
                )
            if (
                existing.availability_type == AvailabilityType.RECURRING
                and existing.day_of_week == specific_date.weekday()
            ):
                eff_from = existing.effective_from or date.min
                eff_until = existing.effective_until or date.max
                if eff_from <= specific_date <= eff_until:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Overlaps with recurring {DAY_NAMES[existing.day_of_week]} availability ({existing.start_time.strftime('%H:%M')}-{existing.end_time.strftime('%H:%M')} IST)",
                    )

        elif availability_type == AvailabilityType.RECURRING and day_of_week is not None:
            if (
                existing.availability_type == AvailabilityType.RECURRING
                and existing.day_of_week == day_of_week
                and _dates_overlap(
                    effective_from,
                    effective_until,
                    existing.effective_from,
                    existing.effective_until,
                )
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Overlaps with existing recurring {DAY_NAMES[day_of_week]} availability ({existing.start_time.strftime('%H:%M')}-{existing.end_time.strftime('%H:%M')} IST)",
                )
            if (
                existing.availability_type == AvailabilityType.ONE_TIME
                and existing.specific_date is not None
                and existing.specific_date.weekday() == day_of_week
            ):
                eff_from = effective_from or date.min
                eff_until = effective_until or date.max
                if eff_from <= existing.specific_date <= eff_until:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Overlaps with one-time availability on {existing.specific_date} ({existing.start_time.strftime('%H:%M')}-{existing.end_time.strftime('%H:%M')} IST)",
                    )


def _generate_slots_for_availability(
    db: Session,
    availability: Availability,
    days_ahead: int = 14,
) -> list[InterviewSlot]:
    """Generate bookable InterviewSlot rows from an active Availability rule."""
    if not availability.is_active:
        return []

    today_ist = ist_today()
    target_dates: list[date] = []

    if availability.availability_type == AvailabilityType.ONE_TIME:
        if availability.specific_date and availability.specific_date >= today_ist:
            target_dates.append(availability.specific_date)
    else:
        start_d = max(today_ist, availability.effective_from or today_ist)
        end_d = today_ist + timedelta(days=days_ahead)
        if availability.effective_until:
            end_d = min(end_d, availability.effective_until)
        cur = start_d
        while cur <= end_d:
            if cur.weekday() == availability.day_of_week:
                target_dates.append(cur)
            cur += timedelta(days=1)

    now_utc = utc_now()
    existing_slots = (
        db.execute(
            select(InterviewSlot).where(
                InterviewSlot.interviewer_id == availability.interviewer_id,
                InterviewSlot.end_at_utc >= now_utc,
            )
        )
        .scalars()
        .all()
    )

    created_slots: list[InterviewSlot] = []
    step_minutes = availability.duration_minutes + availability.buffer_minutes

    for target_date in target_dates:
        window_start = datetime.combine(target_date, availability.start_time)
        window_end = datetime.combine(target_date, availability.end_time)
        cursor = window_start

        while cursor + timedelta(minutes=availability.duration_minutes) <= window_end:
            slot_end_local = cursor + timedelta(minutes=availability.duration_minutes)
            start_utc = ist_date_time_to_utc(target_date, cursor.time())
            end_utc = ist_date_time_to_utc(slot_end_local.date(), slot_end_local.time())

            # Skip past slots
            if start_utc <= now_utc:
                cursor += timedelta(minutes=step_minutes)
                continue

            # Check overlap with existing slots for this interviewer
            overlaps_existing = any(
                s.start_at_utc < end_utc and start_utc < s.end_at_utc for s in existing_slots
            )
            if not overlaps_existing:
                slot = InterviewSlot(
                    interviewer_id=availability.interviewer_id,
                    availability_id=availability.id,
                    start_at_utc=start_utc,
                    end_at_utc=end_utc,
                    duration_minutes=availability.duration_minutes,
                    status=SlotStatus.AVAILABLE,
                    version=1,
                )
                db.add(slot)
                existing_slots.append(slot)
                created_slots.append(slot)

            cursor += timedelta(minutes=step_minutes)

    db.flush()
    return created_slots


def create_availability(
    db: Session, interviewer_id: int, payload: AvailabilityCreate
) -> tuple[Availability, list[InterviewSlot]]:
    _validate_no_availability_overlap(
        db=db,
        interviewer_id=interviewer_id,
        availability_type=payload.availability_type,
        specific_date=payload.specific_date,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        effective_from=payload.effective_from,
        effective_until=payload.effective_until,
    )

    availability = Availability(
        interviewer_id=interviewer_id,
        availability_type=payload.availability_type,
        specific_date=payload.specific_date,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        duration_minutes=payload.duration_minutes,
        buffer_minutes=payload.buffer_minutes,
        effective_from=payload.effective_from,
        effective_until=payload.effective_until,
        is_active=True,
    )
    db.add(availability)
    db.flush()

    slots = _generate_slots_for_availability(
        db, availability, days_ahead=payload.generate_days_ahead
    )
    db.commit()
    db.refresh(availability)
    return availability, slots


def update_availability(
    db: Session,
    availability: Availability,
    payload: AvailabilityUpdate,
    days_ahead: int = 14,
) -> tuple[Availability, list[InterviewSlot]]:
    new_specific_date = (
        payload.specific_date if payload.specific_date is not None else availability.specific_date
    )
    new_day_of_week = (
        payload.day_of_week if payload.day_of_week is not None else availability.day_of_week
    )
    new_start = payload.start_time if payload.start_time is not None else availability.start_time
    new_end = payload.end_time if payload.end_time is not None else availability.end_time
    new_duration = (
        payload.duration_minutes
        if payload.duration_minutes is not None
        else availability.duration_minutes
    )
    new_buffer = (
        payload.buffer_minutes
        if payload.buffer_minutes is not None
        else availability.buffer_minutes
    )
    new_eff_from = (
        payload.effective_from if payload.effective_from is not None else availability.effective_from
    )
    new_eff_until = (
        payload.effective_until
        if payload.effective_until is not None
        else availability.effective_until
    )
    new_is_active = (
        payload.is_active if payload.is_active is not None else availability.is_active
    )

    if new_end <= new_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must be strictly after start_time",
        )
    total_minutes = (new_end.hour * 60 + new_end.minute) - (
        new_start.hour * 60 + new_start.minute
    )
    if total_minutes < new_duration:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Availability window is shorter than interview duration",
        )

    if new_is_active:
        _validate_no_availability_overlap(
            db=db,
            interviewer_id=availability.interviewer_id,
            availability_type=availability.availability_type,
            specific_date=new_specific_date,
            day_of_week=new_day_of_week,
            start_time=new_start,
            end_time=new_end,
            effective_from=new_eff_from,
            effective_until=new_eff_until,
            exclude_id=availability.id,
        )

    availability.specific_date = new_specific_date
    availability.day_of_week = new_day_of_week
    availability.start_time = new_start
    availability.end_time = new_end
    availability.duration_minutes = new_duration
    availability.buffer_minutes = new_buffer
    availability.effective_from = new_eff_from
    availability.effective_until = new_eff_until
    availability.is_active = new_is_active

    # Remove unbooked future slots generated by this availability, keeping booked slots intact
    db.execute(
        delete(InterviewSlot).where(
            and_(
                InterviewSlot.availability_id == availability.id,
                InterviewSlot.status == SlotStatus.AVAILABLE,
            )
        )
    )
    db.flush()

    slots = (
        _generate_slots_for_availability(db, availability, days_ahead=days_ahead)
        if new_is_active
        else []
    )
    db.commit()
    db.refresh(availability)
    return availability, slots


def delete_availability(db: Session, availability: Availability) -> None:
    """Delete availability and its unbooked slots; preserve any booked slots."""
    db.execute(
        delete(InterviewSlot).where(
            and_(
                InterviewSlot.availability_id == availability.id,
                InterviewSlot.status == SlotStatus.AVAILABLE,
            )
        )
    )
    db.delete(availability)
    db.commit()


def generate_slots_for_interviewer(
    db: Session, interviewer_id: int, days_ahead: int = 14
) -> list[InterviewSlot]:
    availabilities = (
        db.execute(
            select(Availability).where(
                Availability.interviewer_id == interviewer_id,
                Availability.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    all_created: list[InterviewSlot] = []
    for avail in availabilities:
        all_created.extend(_generate_slots_for_availability(db, avail, days_ahead=days_ahead))
    db.commit()
    return all_created
