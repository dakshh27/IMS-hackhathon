"""Concurrency-safe interview booking, rescheduling, and cancellation service."""

import uuid
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import and_, or_, select, update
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
    ReschedulingHistory,
    SlotStatus,
)
from app.services.email_service import (
    send_booking_notifications,
    send_cancellation_notifications,
    send_reschedule_notifications,
)
from app.utils.timezone import format_ist_human, utc_now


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
            joinedload(Interview.recruiter).joinedload(
                __import__("app.models.user", fromlist=["Recruiter"]).Recruiter.user
            ),
            joinedload(Interview.primary_interviewer).joinedload(Interviewer.user),
            joinedload(Interview.participants)
            .joinedload(InterviewParticipant.interviewer)
            .joinedload(Interviewer.user),
            joinedload(Interview.feedbacks),
            joinedload(Interview.rescheduling_history),
        )
        .where(Interview.id == interview_id)
    )
    return db.execute(stmt).unique().scalar_one()


def book_slot_with_token(
    db: Session,
    token_str: str,
    slot_id: int,
    notes: str | None = None,
) -> Interview:
    """
    Atomically book an interview slot using a unique candidate booking token.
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

        # 2. Lock target slot row (SELECT ... FOR UPDATE)
        slot = db.execute(
            select(InterviewSlot)
            .where(InterviewSlot.id == slot_id)
            .with_for_update()
        ).scalar_one_or_none()

        if not slot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected time slot does not exist",
            )
        if slot.interviewer_id != booking_token.interviewer_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Selected slot does not belong to your assigned interviewer",
            )
        if slot.duration_minutes != booking_token.duration_minutes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Slot duration ({slot.duration_minutes} min) does not match required duration ({booking_token.duration_minutes} min)",
            )
        if slot.start_at_utc <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot book a time slot in the past",
            )
        if slot.status != SlotStatus.AVAILABLE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This time slot is no longer available",
            )

        # 3. Lock all participant interviewer rows in sorted order to avoid deadlocks
        participant_ids = sorted(
            {booking_token.interviewer_id, *(booking_token.panel_interviewer_ids or [])}
        )
        interviewers = (
            db.execute(
                select(Interviewer)
                .where(Interviewer.id.in_(participant_ids))
                .order_by(Interviewer.id)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        primary_interviewer = next(
            (iv for iv in interviewers if iv.id == booking_token.interviewer_id), None
        )
        if not primary_interviewer:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assigned interviewer not found",
            )

        # 4. Revalidate no overlapping active interview for any participant
        if _check_interviewer_overlap(
            db, participant_ids, slot.start_at_utc, slot.end_at_utc
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Interviewer has a conflicting interview at this time",
            )

        # 5. Atomic conditional slot claim (guarantees single winner even on non-locking engines)
        slot_update = db.execute(
            update(InterviewSlot)
            .where(
                InterviewSlot.id == slot.id,
                InterviewSlot.status == SlotStatus.AVAILABLE,
            )
            .values(
                status=SlotStatus.BOOKED,
                version=InterviewSlot.version + 1,
                updated_at=now,
            )
        )
        if slot_update.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This time slot was just booked by another candidate",
            )

        # Ensure SQLAlchemy session identity map reflects updated status cleanly
        db.expire(slot)

        candidate = db.get(Candidate, booking_token.candidate_id)
        if not candidate:
            db.rollback()
            raise HTTPException(status_code=404, detail="Candidate not found")

        job_title = booking_token.job_role.title if booking_token.job_role else "Interview"
        interview_uid = f"interview-{uuid.uuid4()}@interviewflow.local"
        meeting_link = f"{primary_interviewer.meeting_link.rstrip('/')}/{uuid.uuid4().hex[:8]}"

        interview = Interview(
            uid=interview_uid,
            candidate_id=candidate.id,
            job_role_id=booking_token.job_role_id,
            recruiter_id=candidate.recruiter_id,
            primary_interviewer_id=booking_token.interviewer_id,
            slot_id=slot.id,
            active_lock_key=1,
            title=f"{job_title} Interview - {candidate.full_name}",
            interview_type=booking_token.interview_type,
            scheduled_start_utc=slot.start_at_utc,
            scheduled_end_utc=slot.end_at_utc,
            duration_minutes=slot.duration_minutes,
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
    slot_id: int,
    panel_interviewer_ids: list[int] | None = None,
    interview_type: InterviewType = InterviewType.TECHNICAL,
    notes: str | None = None,
) -> Interview:
    """Recruiter-initiated atomic booking of a slot for a candidate."""
    now = utc_now()
    try:
        candidate = db.get(Candidate, candidate_id)
        if not candidate or candidate.is_archived:
            raise HTTPException(status_code=404, detail="Active candidate not found")

        slot = db.execute(
            select(InterviewSlot).where(InterviewSlot.id == slot_id).with_for_update()
        ).scalar_one_or_none()
        if not slot:
            raise HTTPException(status_code=404, detail="Slot not found")
        if slot.start_at_utc <= now:
            raise HTTPException(status_code=400, detail="Cannot book a slot in the past")
        if slot.status != SlotStatus.AVAILABLE:
            raise HTTPException(status_code=409, detail="Slot is already booked or unavailable")

        participant_ids = sorted({slot.interviewer_id, *(panel_interviewer_ids or [])})
        interviewers = (
            db.execute(
                select(Interviewer)
                .where(Interviewer.id.in_(participant_ids))
                .order_by(Interviewer.id)
                .with_for_update()
            )
            .scalars()
            .all()
        )
        if len(interviewers) != len(participant_ids):
            raise HTTPException(status_code=404, detail="One or more interviewers not found")

        primary_interviewer = next(iv for iv in interviewers if iv.id == slot.interviewer_id)

        if _check_interviewer_overlap(db, participant_ids, slot.start_at_utc, slot.end_at_utc):
            raise HTTPException(
                status_code=409,
                detail="One or more interviewers already have a conflicting interview",
            )

        slot_update = db.execute(
            update(InterviewSlot)
            .where(InterviewSlot.id == slot.id, InterviewSlot.status == SlotStatus.AVAILABLE)
            .values(status=SlotStatus.BOOKED, version=InterviewSlot.version + 1, updated_at=now)
        )
        if slot_update.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="Slot was concurrently booked")

        db.expire(slot)
        job_title = candidate.job_role.title if candidate.job_role else "Interview"
        interview = Interview(
            uid=f"interview-{uuid.uuid4()}@interviewflow.local",
            candidate_id=candidate.id,
            job_role_id=candidate.job_role_id,
            recruiter_id=candidate.recruiter_id,
            primary_interviewer_id=slot.interviewer_id,
            slot_id=slot.id,
            active_lock_key=1,
            title=f"{job_title} Interview - {candidate.full_name}",
            interview_type=interview_type,
            scheduled_start_utc=slot.start_at_utc,
            scheduled_end_utc=slot.end_at_utc,
            duration_minutes=slot.duration_minutes,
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
                    is_lead=(iv_id == slot.interviewer_id),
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
    new_slot_id: int,
    changed_by_user_id: int | None,
    changed_by_role: str,
    reason: str | None = None,
) -> Interview:
    """Atomically reschedule an existing interview to a new available slot."""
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
        if interview.slot_id == new_slot_id:
            raise HTTPException(status_code=400, detail="New slot must differ from current slot")

        # Lock slots in ascending ID order to avoid deadlocks
        slot_ids = sorted([sid for sid in [interview.slot_id, new_slot_id] if sid is not None])
        locked_slots = {
            s.id: s
            for s in db.execute(
                select(InterviewSlot)
                .where(InterviewSlot.id.in_(slot_ids))
                .order_by(InterviewSlot.id)
                .with_for_update()
            )
            .scalars()
            .all()
        }

        new_slot = locked_slots.get(new_slot_id)
        if not new_slot:
            raise HTTPException(status_code=404, detail="New time slot not found")
        if new_slot.interviewer_id != interview.primary_interviewer_id:
            raise HTTPException(
                status_code=400,
                detail="New slot must belong to the primary interviewer",
            )
        if new_slot.start_at_utc <= now:
            raise HTTPException(status_code=400, detail="New slot must be in the future")
        if new_slot.status != SlotStatus.AVAILABLE:
            raise HTTPException(status_code=409, detail="Selected new slot is not available")

        participant_ids = [
            p.interviewer_id
            for p in db.execute(
                select(InterviewParticipant).where(
                    InterviewParticipant.interview_id == interview.id
                )
            )
            .scalars()
            .all()
        ] or [interview.primary_interviewer_id]

        if _check_interviewer_overlap(
            db,
            participant_ids,
            new_slot.start_at_utc,
            new_slot.end_at_utc,
            exclude_interview_id=interview.id,
        ):
            raise HTTPException(
                status_code=409,
                detail="Interviewer has a conflicting interview at the requested new time",
            )

        claim_res = db.execute(
            update(InterviewSlot)
            .where(
                InterviewSlot.id == new_slot.id,
                InterviewSlot.status == SlotStatus.AVAILABLE,
            )
            .values(
                status=SlotStatus.BOOKED,
                version=InterviewSlot.version + 1,
                updated_at=now,
            )
        )
        if claim_res.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="Selected new slot was concurrently booked")

        old_slot_id = interview.slot_id
        old_start_utc = interview.scheduled_start_utc
        old_end_utc = interview.scheduled_end_utc
        old_start_ist = format_ist_human(old_start_utc) or ""

        if old_slot_id and old_slot_id in locked_slots:
            old_slot = locked_slots[old_slot_id]
            if old_slot.start_at_utc > now:
                old_slot.status = SlotStatus.AVAILABLE
            old_slot.version += 1

        db.add(
            ReschedulingHistory(
                interview_id=interview.id,
                previous_slot_id=old_slot_id,
                new_slot_id=new_slot.id,
                previous_start_utc=old_start_utc,
                previous_end_utc=old_end_utc,
                new_start_utc=new_slot.start_at_utc,
                new_end_utc=new_slot.end_at_utc,
                changed_by_user_id=changed_by_user_id,
                changed_by_role=changed_by_role,
                reason=reason,
            )
        )

        interview.slot_id = new_slot.id
        interview.scheduled_start_utc = new_slot.start_at_utc
        interview.scheduled_end_utc = new_slot.end_at_utc
        interview.duration_minutes = new_slot.duration_minutes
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
    send_reschedule_notifications(db, full_interview, old_start_ist)
    return full_interview


def cancel_interview(
    db: Session,
    interview_id: int,
    reason: str | None = None,
) -> Interview:
    """Cancel an interview, free its future slot, release unique lock, and send cancellation .ics."""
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

    if interview.slot_id:
        slot = db.execute(
            select(InterviewSlot).where(InterviewSlot.id == interview.slot_id).with_for_update()
        ).scalar_one_or_none()
        if slot:
            if slot.start_at_utc > now:
                slot.status = SlotStatus.AVAILABLE
            slot.version += 1

    interview.status = InterviewStatus.CANCELLED
    interview.active_lock_key = None
    interview.ics_sequence += 1
    interview.cancelled_reason = reason or "Cancelled"
    db.commit()

    full_interview = _load_interview_full(db, interview.id)
    send_cancellation_notifications(db, full_interview)
    return full_interview
