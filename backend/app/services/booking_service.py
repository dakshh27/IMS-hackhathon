"""Concurrency-safe interview booking, panel reservation, rescheduling, and cancellation service."""

from datetime import datetime, timedelta, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, joinedload

from app.models import (
    BookingToken,
    Candidate,
    CandidateStage,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    InterviewType,
    Interviewer,
    Recruiter,
    ReschedulingHistory,
    SlotStatus,
)
from app.services.email_service import (
    send_booking_notifications,
    send_cancellation_notifications,
    send_reschedule_notifications,
)
from app.services.panel_service import has_availability_coverage
from app.utils.timezone import format_ist_human, utc_now


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _check_interviewer_overlap(
    db: Session,
    interviewer_ids: list[int],
    start_utc: datetime,
    end_utc: datetime,
    exclude_interview_id: int | None = None,
) -> bool:
    """Return True if any participant interviewer already has an active overlapping interview."""
    active_statuses = [InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED]
    stmt = (
        select(Interview.id)
        .outerjoin(InterviewParticipant, InterviewParticipant.interview_id == Interview.id)
        .where(
            Interview.status.in_(active_statuses),
            Interview.scheduled_start_utc < end_utc,
            Interview.scheduled_end_utc > start_utc,
            or_(
                Interview.primary_interviewer_id.in_(interviewer_ids),
                InterviewParticipant.interviewer_id.in_(interviewer_ids),
            ),
        )
    )
    if exclude_interview_id is not None:
        stmt = stmt.where(Interview.id != exclude_interview_id)

    conflict = db.execute(stmt.limit(1)).scalar_one_or_none()
    return conflict is not None


def _load_interview_full(db: Session, interview_id: int) -> Interview:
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
            joinedload(Interview.participants).joinedload(InterviewParticipant.slot),
            joinedload(Interview.feedbacks),
            joinedload(Interview.rescheduling_history),
        )
        .where(Interview.id == interview_id)
    )
    return db.execute(stmt).unique().scalar_one()


def _reserve_slots_for_participants(
    db: Session,
    participant_ids: list[int],
    start_utc: datetime,
    end_utc: datetime,
    duration_minutes: int,
    now: datetime,
    exclude_interview_id: int | None = None,
    exclude_slot_ids: set[int] | None = None,
    require_availability_coverage: bool = False,
) -> dict[int, int]:
    """
    Lock all participating Interviewer rows (sorted by ID) and overlapping InterviewSlot rows,
    revalidate availability & zero conflicts, and atomically reserve one BOOKED slot per interviewer.
    Returns {interviewer_id: reserved_slot_id}.
    """
    sorted_ids = sorted(set(participant_ids))
    excluded_slots = exclude_slot_ids or set()

    # 1. Lock all interviewer rows in ascending ID order to avoid deadlocks
    interviewers = (
        db.execute(
            select(Interviewer)
            .where(Interviewer.id.in_(sorted_ids))
            .order_by(Interviewer.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    iv_map = {iv.id: iv for iv in interviewers}
    if len(iv_map) != len(sorted_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more assigned interviewers not found",
        )

    for iid in sorted_ids:
        if not iv_map[iid].is_accepting_interviews:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="One or more interviewers are currently unavailable",
            )
        if require_availability_coverage and not has_availability_coverage(
            db, iid, start_utc, end_utc
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="One or more interviewers do not have active availability covering this slot",
            )

    # 2. Lock all overlapping slots for these interviewers
    overlapping_slots = (
        db.execute(
            select(InterviewSlot)
            .where(
                InterviewSlot.interviewer_id.in_(sorted_ids),
                InterviewSlot.start_at_utc < end_utc,
                InterviewSlot.end_at_utc > start_utc,
            )
            .order_by(InterviewSlot.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )

    for sl in overlapping_slots:
        if sl.id in excluded_slots:
            if sl.status == SlotStatus.BLOCKED:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Interviewer time slot is blocked/unavailable",
                )
            continue
        if sl.status in {SlotStatus.BOOKED, SlotStatus.BLOCKED}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This time slot is already booked or blocked for one of the interviewers",
            )

    # 3. Revalidate no overlapping active interviews
    if _check_interviewer_overlap(
        db, sorted_ids, start_utc, end_utc, exclude_interview_id=exclude_interview_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="One or more interviewers have a conflicting interview at this time",
        )

    # 4. Reserve one exact BOOKED slot per participant interviewer
    reserved_slot_ids: dict[int, int] = {}
    slots_by_iv: dict[int, list[InterviewSlot]] = {iid: [] for iid in sorted_ids}
    for sl in overlapping_slots:
        slots_by_iv[sl.interviewer_id].append(sl)

    for iid in sorted_ids:
        iv_slots = slots_by_iv[iid]
        exact = next(
            (
                s
                for s in iv_slots
                if s.start_at_utc == start_utc and s.duration_minutes == duration_minutes
            ),
            None,
        )

        # Clean up any other unbooked AVAILABLE sub-slots overlapping [start_utc, end_utc)
        for s in iv_slots:
            if exact and s.id == exact.id:
                continue
            if s.id not in excluded_slots and s.status == SlotStatus.AVAILABLE:
                db.delete(s)
        db.flush()

        if exact is not None:
            if exact.id not in excluded_slots:
                upd = db.execute(
                    update(InterviewSlot)
                    .where(
                        InterviewSlot.id == exact.id,
                        InterviewSlot.status == SlotStatus.AVAILABLE,
                    )
                    .values(
                        status=SlotStatus.BOOKED,
                        version=InterviewSlot.version + 1,
                        updated_at=now,
                    )
                )
                if upd.rowcount != 1:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="This time slot was just booked concurrently",
                    )
                db.expire(exact)
            else:
                exact.status = SlotStatus.BOOKED
                exact.version += 1
            reserved_slot_ids[iid] = exact.id
        else:
            new_slot = InterviewSlot(
                interviewer_id=iid,
                availability_id=None,
                start_at_utc=start_utc,
                end_at_utc=end_utc,
                duration_minutes=duration_minutes,
                status=SlotStatus.BOOKED,
                version=1,
            )
            db.add(new_slot)
            db.flush()
            reserved_slot_ids[iid] = new_slot.id

    return reserved_slot_ids


def _release_slot_if_bookable(db: Session, slot_id: int | None, now: datetime) -> None:
    if not slot_id:
        return
    slot = db.execute(
        select(InterviewSlot).where(InterviewSlot.id == slot_id).with_for_update()
    ).scalar_one_or_none()
    if not slot:
        return
    # Preserve BLOCKED status if an interviewer explicitly marked that time unavailable
    if slot.status == SlotStatus.BOOKED and slot.start_at_utc > now:
        slot.status = SlotStatus.AVAILABLE
    slot.version += 1


def book_slot_with_token(
    db: Session,
    token_str: str,
    slot_id: int | None = None,
    start_at_utc: datetime | None = None,
    notes: str | None = None,
) -> Interview:
    """
    Atomically book an interview slot (single or multi-interviewer panel) using a unique token.
    Uses SELECT ... FOR UPDATE, atomic conditional slot UPDATE, and DB unique constraints
    to guarantee zero double-booking under concurrent requests.
    """
    now = utc_now()
    try:
        # 1. Lock booking token row
        booking_token = db.execute(
            select(BookingToken)
            .where(BookingToken.token == token_str)
            .with_for_update()
        ).scalar_one_or_none()

        if not booking_token:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid booking token",
            )
        if booking_token.is_revoked:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This booking link has been revoked",
            )
        if booking_token.expires_at_utc <= now:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This booking link has expired",
            )
        if booking_token.is_used or booking_token.interview_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This booking link has already been used to schedule an interview",
            )

        participant_ids = sorted(
            {booking_token.interviewer_id, *(booking_token.panel_interviewer_ids or [])}
        )
        is_panel = len(participant_ids) > 1

        if slot_id is not None:
            target_slot = db.execute(
                select(InterviewSlot)
                .where(InterviewSlot.id == slot_id)
                .with_for_update()
            ).scalar_one_or_none()
            if not target_slot:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Selected time slot does not exist",
                )
            if target_slot.interviewer_id != booking_token.interviewer_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Selected slot does not belong to your assigned interviewer",
                )
            if target_slot.duration_minutes != booking_token.duration_minutes:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Slot duration ({target_slot.duration_minutes} min) does not match "
                        f"required duration ({booking_token.duration_minutes} min)"
                    ),
                )
            chosen_start = target_slot.start_at_utc
            chosen_end = target_slot.end_at_utc
        elif start_at_utc is not None:
            chosen_start = _normalize_utc(start_at_utc)
            chosen_end = chosen_start + timedelta(minutes=booking_token.duration_minutes)
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Provide either slot_id or start_at_utc",
            )

        if chosen_start <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot book a time slot in the past",
            )

        reserved_map = _reserve_slots_for_participants(
            db=db,
            participant_ids=participant_ids,
            start_utc=chosen_start,
            end_utc=chosen_end,
            duration_minutes=booking_token.duration_minutes,
            now=now,
            require_availability_coverage=is_panel,
        )

        primary_interviewer = db.get(Interviewer, booking_token.interviewer_id)
        candidate = db.get(Candidate, booking_token.candidate_id)
        if not candidate or not primary_interviewer:
            db.rollback()
            raise HTTPException(status_code=404, detail="Candidate or interviewer not found")

        job_title = booking_token.job_role.title if booking_token.job_role else "Interview"
        interview_uid = f"interview-{uuid.uuid4()}@interviewflow.local"
        meeting_link = f"{primary_interviewer.meeting_link.rstrip('/')}/{uuid.uuid4().hex[:8]}"
        primary_slot_id = reserved_map[booking_token.interviewer_id]

        interview = Interview(
            uid=interview_uid,
            candidate_id=candidate.id,
            job_role_id=booking_token.job_role_id,
            recruiter_id=candidate.recruiter_id,
            primary_interviewer_id=booking_token.interviewer_id,
            slot_id=primary_slot_id,
            active_lock_key=1,
            title=f"{job_title} {'Panel ' if is_panel else ''}Interview - {candidate.full_name}",
            interview_type=booking_token.interview_type,
            scheduled_start_utc=chosen_start,
            scheduled_end_utc=chosen_end,
            duration_minutes=booking_token.duration_minutes,
            meeting_link=meeting_link,
            location="Virtual - InterviewFlow Meet",
            status=InterviewStatus.SCHEDULED,
            ics_sequence=0,
            notes=notes,
        )
        db.add(interview)
        db.flush()

        for iv_id in participant_ids:
            db.add(
                InterviewParticipant(
                    interview_id=interview.id,
                    interviewer_id=iv_id,
                    slot_id=reserved_map[iv_id],
                    active_lock_key=1,
                    is_lead=(iv_id == booking_token.interviewer_id),
                    rsvp_status="pending",
                )
            )

        token_update = db.execute(
            update(BookingToken)
            .where(
                BookingToken.id == booking_token.id,
                BookingToken.is_used.is_(False),
            )
            .values(
                is_used=True,
                used_at_utc=now,
                interview_id=interview.id,
                updated_at=now,
            )
        )
        if token_update.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Booking token was already consumed concurrently",
            )

        candidate.stage = CandidateStage.SCHEDULED
        db.commit()

    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Concurrent booking conflict detected. Please select another slot.",
        ) from exc

    full_interview = _load_interview_full(db, interview.id)
    send_booking_notifications(db, full_interview)
    return full_interview


def book_slot_direct(
    db: Session,
    candidate_id: int,
    slot_id: int | None = None,
    start_at_utc: datetime | None = None,
    panel_interviewer_ids: list[int] | None = None,
    duration_minutes: int | None = None,
    interview_type: InterviewType = InterviewType.TECHNICAL,
    notes: str | None = None,
) -> Interview:
    """Recruiter-initiated atomic booking (single or multi-interviewer panel) for a candidate."""
    now = utc_now()
    try:
        candidate = db.get(Candidate, candidate_id)
        if not candidate or candidate.is_archived:
            raise HTTPException(status_code=404, detail="Active candidate not found")

        if slot_id is not None:
            slot = db.execute(
                select(InterviewSlot).where(InterviewSlot.id == slot_id).with_for_update()
            ).scalar_one_or_none()
            if not slot:
                raise HTTPException(status_code=404, detail="Slot not found")
            primary_iv_id = slot.interviewer_id
            chosen_start = slot.start_at_utc
            chosen_end = slot.end_at_utc
            chosen_dur = slot.duration_minutes
            participant_ids = sorted({primary_iv_id, *(panel_interviewer_ids or [])})
        elif start_at_utc is not None and panel_interviewer_ids:
            ordered_unique = list(dict.fromkeys(panel_interviewer_ids))
            primary_iv_id = ordered_unique[0]
            participant_ids = sorted(ordered_unique)
            chosen_dur = duration_minutes or 60
            chosen_start = _normalize_utc(start_at_utc)
            chosen_end = chosen_start + timedelta(minutes=chosen_dur)
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide slot_id or (start_at_utc + panel_interviewer_ids)",
            )

        if chosen_start <= now:
            raise HTTPException(status_code=400, detail="Cannot book a slot in the past")

        is_panel = len(participant_ids) > 1
        reserved_map = _reserve_slots_for_participants(
            db=db,
            participant_ids=participant_ids,
            start_utc=chosen_start,
            end_utc=chosen_end,
            duration_minutes=chosen_dur,
            now=now,
            require_availability_coverage=is_panel,
        )

        primary_interviewer = db.get(Interviewer, primary_iv_id)
        if not primary_interviewer:
            raise HTTPException(status_code=404, detail="Primary interviewer not found")

        job_title = candidate.job_role.title if candidate.job_role else "Interview"
        interview = Interview(
            uid=f"interview-{uuid.uuid4()}@interviewflow.local",
            candidate_id=candidate.id,
            job_role_id=candidate.job_role_id,
            recruiter_id=candidate.recruiter_id,
            primary_interviewer_id=primary_iv_id,
            slot_id=reserved_map[primary_iv_id],
            active_lock_key=1,
            title=f"{job_title} {'Panel ' if is_panel else ''}Interview - {candidate.full_name}",
            interview_type=interview_type,
            scheduled_start_utc=chosen_start,
            scheduled_end_utc=chosen_end,
            duration_minutes=chosen_dur,
            meeting_link=f"{primary_interviewer.meeting_link.rstrip('/')}/{uuid.uuid4().hex[:8]}",
            location="Virtual - InterviewFlow Meet",
            status=InterviewStatus.SCHEDULED,
            ics_sequence=0,
            notes=notes,
        )
        db.add(interview)
        db.flush()

        for iv_id in participant_ids:
            db.add(
                InterviewParticipant(
                    interview_id=interview.id,
                    interviewer_id=iv_id,
                    slot_id=reserved_map[iv_id],
                    active_lock_key=1,
                    is_lead=(iv_id == primary_iv_id),
                    rsvp_status="pending",
                )
            )
        candidate.stage = CandidateStage.SCHEDULED
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Concurrent booking conflict detected. Please select another slot.",
        ) from exc

    full_interview = _load_interview_full(db, interview.id)
    send_booking_notifications(db, full_interview)
    return full_interview


def reschedule_interview(
    db: Session,
    interview_id: int,
    new_slot_id: int | None = None,
    new_start_at_utc: datetime | None = None,
    changed_by_user_id: int | None = None,
    changed_by_role: str = "recruiter",
    reason: str | None = None,
) -> Interview:
    """
    Atomically reschedule an existing single or panel interview to a new valid slot.
    If any validation or reservation step fails, the transaction rolls back completely,
    leaving the original booking untouched.
    """
    now = utc_now()
    try:
        interview = db.execute(
            select(Interview).where(Interview.id == interview_id).with_for_update()
        ).scalar_one_or_none()
        if not interview:
            raise HTTPException(status_code=404, detail="Interview not found")
        if interview.status not in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot reschedule an interview with status '{interview.status.value}'",
            )

        participants = (
            db.execute(
                select(InterviewParticipant)
                .where(InterviewParticipant.interview_id == interview.id)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        participant_ids = sorted(
            {interview.primary_interviewer_id, *(p.interviewer_id for p in participants)}
        )
        is_panel = len(participant_ids) > 1

        if new_slot_id is not None:
            if interview.slot_id == new_slot_id:
                raise HTTPException(status_code=400, detail="New slot must differ from current slot")
            new_slot = db.execute(
                select(InterviewSlot).where(InterviewSlot.id == new_slot_id).with_for_update()
            ).scalar_one_or_none()
            if not new_slot:
                raise HTTPException(status_code=404, detail="New time slot not found")
            if new_slot.interviewer_id != interview.primary_interviewer_id:
                raise HTTPException(
                    status_code=400,
                    detail="New slot must belong to the primary interviewer",
                )
            chosen_start = new_slot.start_at_utc
            chosen_end = new_slot.end_at_utc
            chosen_dur = new_slot.duration_minutes
        elif new_start_at_utc is not None:
            chosen_start = _normalize_utc(new_start_at_utc)
            chosen_dur = interview.duration_minutes
            chosen_end = chosen_start + timedelta(minutes=chosen_dur)
            if chosen_start == interview.scheduled_start_utc:
                raise HTTPException(
                    status_code=400, detail="New time must differ from current interview time"
                )
        else:
            raise HTTPException(status_code=422, detail="Provide new_slot_id or new_start_at_utc")

        if chosen_start <= now:
            raise HTTPException(status_code=400, detail="New slot must be in the future")

        old_slot_ids_set = {
            sid for sid in [interview.slot_id, *(p.slot_id for p in participants)] if sid is not None
        }

        reserved_map = _reserve_slots_for_participants(
            db=db,
            participant_ids=participant_ids,
            start_utc=chosen_start,
            end_utc=chosen_end,
            duration_minutes=chosen_dur,
            now=now,
            exclude_interview_id=interview.id,
            exclude_slot_ids=old_slot_ids_set,
            require_availability_coverage=is_panel,
        )

        old_primary_slot_id = interview.slot_id
        old_start_utc = interview.scheduled_start_utc
        old_end_utc = interview.scheduled_end_utc
        old_start_ist = format_ist_human(old_start_utc) or ""
        old_end_ist = format_ist_human(old_end_utc) or ""
        new_primary_slot_id = reserved_map[interview.primary_interviewer_id]

        # Move participant slot pointers to newly reserved slots, then release old slots
        old_participant_slots: list[int] = []
        for p in participants:
            if p.slot_id and p.slot_id != reserved_map.get(p.interviewer_id):
                old_participant_slots.append(p.slot_id)
            p.slot_id = reserved_map[p.interviewer_id]
            p.active_lock_key = 1

        if old_primary_slot_id and old_primary_slot_id not in old_participant_slots:
            if old_primary_slot_id != new_primary_slot_id:
                old_participant_slots.append(old_primary_slot_id)

        db.flush()
        for old_sid in old_participant_slots:
            if old_sid not in reserved_map.values():
                _release_slot_if_bookable(db, old_sid, now)

        db.add(
            ReschedulingHistory(
                interview_id=interview.id,
                previous_slot_id=old_primary_slot_id,
                new_slot_id=new_primary_slot_id,
                previous_start_utc=old_start_utc,
                previous_end_utc=old_end_utc,
                new_start_utc=chosen_start,
                new_end_utc=chosen_end,
                changed_by_user_id=changed_by_user_id,
                changed_by_role=changed_by_role,
                reason=reason,
            )
        )

        interview.slot_id = new_primary_slot_id
        interview.active_lock_key = 1
        interview.scheduled_start_utc = chosen_start
        interview.scheduled_end_utc = chosen_end
        interview.duration_minutes = chosen_dur
        interview.status = InterviewStatus.RESCHEDULED
        interview.ics_sequence += 1
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Concurrent rescheduling conflict detected. Please retry.",
        ) from exc

    full_interview = _load_interview_full(db, interview.id)
    send_reschedule_notifications(
        db,
        full_interview,
        old_start_ist,
        old_end_ist=old_end_ist,
        reason=reason,
    )
    return full_interview


def cancel_interview(
    db: Session,
    interview_id: int,
    reason: str | None = None,
) -> Interview:
    """Cancel an interview, release all participant slots, clear unique locks, and send cancellation .ics."""
    now = utc_now()
    interview = db.execute(
        select(Interview).where(Interview.id == interview_id).with_for_update()
    ).scalar_one_or_none()
    if not interview:
        raise HTTPException(status_code=404, detail="Interview not found")
    if interview.status == InterviewStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="Interview is already cancelled")
    if interview.status == InterviewStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Cannot cancel a completed interview")

    participants = (
        db.execute(
            select(InterviewParticipant)
            .where(InterviewParticipant.interview_id == interview.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    released_ids: set[int] = set()
    for p in participants:
        if p.slot_id and p.slot_id not in released_ids:
            _release_slot_if_bookable(db, p.slot_id, now)
            released_ids.add(p.slot_id)
        p.active_lock_key = None

    if interview.slot_id and interview.slot_id not in released_ids:
        _release_slot_if_bookable(db, interview.slot_id, now)

    interview.status = InterviewStatus.CANCELLED
    interview.active_lock_key = None
    interview.ics_sequence += 1
    interview.cancelled_reason = reason or "Cancelled"
    db.commit()

    full_interview = _load_interview_full(db, interview.id)
    send_cancellation_notifications(db, full_interview)
    return full_interview
