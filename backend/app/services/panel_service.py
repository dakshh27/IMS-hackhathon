"""Panel interview common-availability intersection, conflict detection, and demo setup service."""

from datetime import date, datetime, time, timedelta
import secrets
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.models import (
    Availability,
    AvailabilityType,
    BookingToken,
    Candidate,
    CandidateStage,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    InterviewType,
    Interviewer,
    JobRole,
    Recruiter,
    SlotStatus,
    User,
    UserRole,
)
from app.schemas.booking import (
    CommonSlotOut,
    PanelConflictDetailOut,
    PanelInterviewStatusOut,
)
from app.security.password import hash_password
from app.services.availability_service import _generate_slots_for_availability
from app.utils.timezone import (
    IST_ZONE,
    ist_date_time_to_utc,
    ist_today,
    utc_now,
    utc_to_ist,
)


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None)
    return dt


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    sorted_iv = sorted(intervals, key=lambda x: (x[0], x[1]))
    merged: list[tuple[datetime, datetime]] = [sorted_iv[0]]
    for s, e in sorted_iv[1:]:
        ls, le = merged[-1]
        if s <= le:
            merged[-1] = (ls, max(le, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_intervals(
    base: list[tuple[datetime, datetime]],
    busy: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    if not base:
        return []
    if not busy:
        return base
    merged_busy = _merge_intervals(busy)
    result: list[tuple[datetime, datetime]] = []
    for bs, be in base:
        cur_start = bs
        for zs, ze in merged_busy:
            if ze <= cur_start:
                continue
            if zs >= be:
                break
            if zs > cur_start:
                result.append((cur_start, min(zs, be)))
            cur_start = max(cur_start, ze)
            if cur_start >= be:
                break
        if cur_start < be:
            result.append((cur_start, be))
    return result


def _intersect_two_lists(
    a: list[tuple[datetime, datetime]],
    b: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    res: list[tuple[datetime, datetime]] = []
    i, j = 0, 0
    while i < len(a) and j < len(b):
        s = max(a[i][0], b[j][0])
        e = min(a[i][1], b[j][1])
        if s < e:
            res.append((s, e))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return res


def _day_availability_intervals_utc(
    avails: list[Availability], local_date: date
) -> list[tuple[datetime, datetime]]:
    intervals: list[tuple[datetime, datetime]] = []
    wd = local_date.weekday()
    for av in avails:
        if not av.is_active:
            continue
        if av.availability_type == AvailabilityType.ONE_TIME:
            if av.specific_date == local_date:
                s_utc = ist_date_time_to_utc(local_date, av.start_time)
                e_utc = ist_date_time_to_utc(local_date, av.end_time)
                intervals.append((s_utc, e_utc))
        else:
            if av.day_of_week == wd:
                eff_from = av.effective_from or date.min
                eff_until = av.effective_until or date.max
                if eff_from <= local_date <= eff_until:
                    s_utc = ist_date_time_to_utc(local_date, av.start_time)
                    e_utc = ist_date_time_to_utc(local_date, av.end_time)
                    intervals.append((s_utc, e_utc))
    return _merge_intervals(intervals)


def has_availability_coverage(
    db: Session,
    interviewer_id: int,
    start_utc: datetime,
    end_utc: datetime,
) -> bool:
    """Return True if interviewer has active Availability covering [start_utc, end_utc)."""
    iv = db.get(Interviewer, interviewer_id)
    if not iv or not iv.is_accepting_interviews:
        return False

    start_ist = utc_to_ist(start_utc)
    end_ist = utc_to_ist(end_utc)
    if not start_ist or not end_ist:
        return False

    avails = (
        db.execute(
            select(Availability).where(
                Availability.interviewer_id == interviewer_id,
                Availability.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    candidate_dates = {start_ist.date(), end_ist.date()}
    merged: list[tuple[datetime, datetime]] = []
    for d in candidate_dates:
        merged.extend(_day_availability_intervals_utc(avails, d))
    merged = _merge_intervals(merged)
    s_norm = _normalize_utc(start_utc)
    e_norm = _normalize_utc(end_utc)
    return any(av_s <= s_norm and e_norm <= av_e for av_s, av_e in merged)


def compute_common_slots(
    db: Session,
    interviewer_ids: list[int],
    duration_minutes: int = 60,
    days_ahead: int = 14,
    exclude_interview_id: Optional[int] = None,
    exclude_start_utc: Optional[datetime] = None,
) -> list[CommonSlotOut]:
    """
    Dynamically intersect active availability of all interviewers, subtract all
    booked/blocked slots and conflicting interviews, and slice into common bookable slots.
    """
    if duration_minutes not in {30, 45, 60}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="duration_minutes must be 30, 45, or 60",
        )

    unique_ids = list(dict.fromkeys(interviewer_ids))
    if not unique_ids:
        return []

    interviewers = (
        db.execute(
            select(Interviewer)
            .options(joinedload(Interviewer.user))
            .where(Interviewer.id.in_(unique_ids))
        )
        .unique()
        .scalars()
        .all()
    )
    iv_map = {iv.id: iv for iv in interviewers}
    if len(iv_map) != len(unique_ids):
        raise HTTPException(status_code=404, detail="One or more interviewers not found")

    if any(not iv_map[iid].is_accepting_interviews for iid in unique_ids):
        return []

    now = utc_now()
    today_ist = ist_today()
    horizon_utc = ist_date_time_to_utc(today_ist + timedelta(days=days_ahead + 1), time(23, 59, 59))

    # Fetch active availability rules
    all_avails = (
        db.execute(
            select(Availability).where(
                Availability.interviewer_id.in_(unique_ids),
                Availability.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )
    avails_by_iv: dict[int, list[Availability]] = {iid: [] for iid in unique_ids}
    for av in all_avails:
        avails_by_iv[av.interviewer_id].append(av)

    # Fetch slots that are BOOKED or BLOCKED (plus AVAILABLE for primary slot lookup)
    all_slots = (
        db.execute(
            select(InterviewSlot).where(
                InterviewSlot.interviewer_id.in_(unique_ids),
                InterviewSlot.end_at_utc > now,
                InterviewSlot.start_at_utc <= horizon_utc,
            )
        )
        .scalars()
        .all()
    )

    # If rescheduling an existing interview, identify its currently held slot IDs
    excluded_slot_ids: set[int] = set()
    if exclude_interview_id is not None:
        excl_iv = db.execute(
            select(Interview)
            .options(joinedload(Interview.participants))
            .where(Interview.id == exclude_interview_id)
        ).unique().scalar_one_or_none()
        if excl_iv:
            if excl_iv.slot_id:
                excluded_slot_ids.add(excl_iv.slot_id)
            for p in excl_iv.participants:
                if p.slot_id:
                    excluded_slot_ids.add(p.slot_id)

    busy_by_iv: dict[int, list[tuple[datetime, datetime]]] = {iid: [] for iid in unique_ids}
    primary_avail_slots: dict[tuple[datetime, int], int] = {}

    for s in all_slots:
        if s.status == SlotStatus.BLOCKED:
            busy_by_iv[s.interviewer_id].append((s.start_at_utc, s.end_at_utc))
        elif s.status == SlotStatus.BOOKED:
            if s.id not in excluded_slot_ids:
                busy_by_iv[s.interviewer_id].append((s.start_at_utc, s.end_at_utc))
        elif s.status == SlotStatus.AVAILABLE and s.interviewer_id == unique_ids[0]:
            primary_avail_slots[(s.start_at_utc, s.duration_minutes)] = s.id

    # Also subtract any active scheduled/rescheduled interviews
    active_interviews = (
        db.execute(
            select(Interview)
            .options(joinedload(Interview.participants))
            .where(
                Interview.status.in_([InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED]),
                Interview.scheduled_end_utc > now,
                Interview.scheduled_start_utc <= horizon_utc,
            )
        )
        .unique()
        .scalars()
        .all()
    )
    for iv_obj in active_interviews:
        if exclude_interview_id is not None and iv_obj.id == exclude_interview_id:
            continue
        involved = {iv_obj.primary_interviewer_id, *(p.interviewer_id for p in iv_obj.participants)}
        for iid in unique_ids:
            if iid in involved:
                busy_by_iv[iid].append((iv_obj.scheduled_start_utc, iv_obj.scheduled_end_utc))

    iv_names = [iv_map[iid].user.full_name if iv_map[iid].user else f"Interviewer #{iid}" for iid in unique_ids]
    excl_start_norm = _normalize_utc(exclude_start_utc) if exclude_start_utc else None

    common_slots: list[CommonSlotOut] = []
    step = timedelta(minutes=duration_minutes)

    for offset in range(days_ahead + 1):
        d = today_ist + timedelta(days=offset)
        per_iv_free: list[list[tuple[datetime, datetime]]] = []
        possible = True
        for iid in unique_ids:
            day_avail = _day_availability_intervals_utc(avails_by_iv[iid], d)
            free_day = _subtract_intervals(day_avail, busy_by_iv[iid])
            if not free_day:
                possible = False
                break
            per_iv_free.append(free_day)

        if not possible:
            continue

        common_intervals = per_iv_free[0]
        for other in per_iv_free[1:]:
            common_intervals = _intersect_two_lists(common_intervals, other)
            if not common_intervals:
                break

        for cs, ce in common_intervals:
            cursor = cs
            while cursor + step <= ce:
                slot_end = cursor + step
                if cursor > now and (excl_start_norm is None or cursor != excl_start_norm):
                    s_ist = utc_to_ist(cursor)
                    e_ist = utc_to_ist(slot_end)
                    common_slots.append(
                        CommonSlotOut(
                            slot_id=primary_avail_slots.get((cursor, duration_minutes)),
                            start_at_utc=cursor,
                            end_at_utc=slot_end,
                            start_at_ist=s_ist.isoformat() if s_ist else "",
                            end_at_ist=e_ist.isoformat() if e_ist else "",
                            date_ist=s_ist.strftime("%Y-%m-%d") if s_ist else "",
                            time_range_ist=(
                                f"{s_ist.strftime('%I:%M %p')} – {e_ist.strftime('%I:%M %p')} IST"
                                if s_ist and e_ist
                                else ""
                            ),
                            duration_minutes=duration_minutes,
                            interviewer_ids=unique_ids,
                            interviewer_names=iv_names,
                        )
                    )
                cursor += step

    common_slots.sort(key=lambda s: s.start_at_utc)
    return common_slots


def evaluate_panel_interview_conflicts(
    db: Session, interview: Interview
) -> PanelInterviewStatusOut:
    """Check whether all participating interviewers remain available for the interview's time."""
    participants = list(interview.participants or [])
    if not participants:
        # Fallback to primary interviewer if no participant rows loaded
        iv = interview.primary_interviewer or db.get(Interviewer, interview.primary_interviewer_id)
        participants_list = [(interview.primary_interviewer_id, iv, None)]
    else:
        participants_list = [
            (p.interviewer_id, p.interviewer or db.get(Interviewer, p.interviewer_id), p.slot_id)
            for p in participants
        ]

    is_active = interview.status in {InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED}
    statuses: list[PanelConflictDetailOut] = []

    for iv_id, iv_obj, part_slot_id in participants_list:
        iv_name = iv_obj.user.full_name if iv_obj and iv_obj.user else f"Interviewer #{iv_id}"
        if not is_active:
            statuses.append(
                PanelConflictDetailOut(
                    interviewer_id=iv_id,
                    interviewer_name=iv_name,
                    is_available=True,
                    reason=None,
                )
            )
            continue

        reason: Optional[str] = None
        if not iv_obj or not iv_obj.is_accepting_interviews:
            reason = "Interviewer is currently not accepting interviews"

        if reason is None:
            blocked_slot = db.execute(
                select(InterviewSlot).where(
                    InterviewSlot.interviewer_id == iv_id,
                    InterviewSlot.status == SlotStatus.BLOCKED,
                    InterviewSlot.start_at_utc < interview.scheduled_end_utc,
                    InterviewSlot.end_at_utc > interview.scheduled_start_utc,
                ).limit(1)
            ).scalar_one_or_none()
            if blocked_slot:
                reason = blocked_slot.block_reason or "Marked unavailable / blocked at this time"

        if reason is None and part_slot_id:
            held_slot = db.get(InterviewSlot, part_slot_id)
            if held_slot and held_slot.status == SlotStatus.BLOCKED:
                reason = held_slot.block_reason or "Original slot was blocked"

        if reason is None:
            conflicting_iv = db.execute(
                select(Interview)
                .outerjoin(InterviewParticipant, InterviewParticipant.interview_id == Interview.id)
                .where(
                    Interview.id != interview.id,
                    Interview.status.in_([InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED]),
                    Interview.scheduled_start_utc < interview.scheduled_end_utc,
                    Interview.scheduled_end_utc > interview.scheduled_start_utc,
                    or_(
                        Interview.primary_interviewer_id == iv_id,
                        InterviewParticipant.interviewer_id == iv_id,
                    ),
                )
                .limit(1)
            ).scalar_one_or_none()
            if conflicting_iv:
                reason = f"Booked for another interview ({conflicting_iv.title})"

        if reason is None and not has_availability_coverage(
            db, iv_id, interview.scheduled_start_utc, interview.scheduled_end_utc
        ):
            reason = "No active availability window covers this interview time"

        statuses.append(
            PanelConflictDetailOut(
                interviewer_id=iv_id,
                interviewer_name=iv_name,
                is_available=(reason is None),
                reason=reason,
            )
        )

    unavailable = [s for s in statuses if not s.is_available]
    return PanelInterviewStatusOut(
        interview_id=interview.id,
        needs_reschedule=len(unavailable) > 0,
        unavailable_interviewers=unavailable,
        participant_statuses=statuses,
    )


def block_interviewer_time(
    db: Session,
    interviewer_id: int,
    slot_id: Optional[int] = None,
    start_at_utc: Optional[datetime] = None,
    end_at_utc: Optional[datetime] = None,
    reason: str = "Unavailable due to another meeting",
) -> InterviewSlot:
    """Mark an interviewer's slot or time range as BLOCKED (unavailable)."""
    iv = db.execute(
        select(Interviewer).where(Interviewer.id == interviewer_id).with_for_update()
    ).scalar_one_or_none()
    if not iv:
        raise HTTPException(status_code=404, detail="Interviewer not found")

    if slot_id is not None:
        slot = db.execute(
            select(InterviewSlot).where(InterviewSlot.id == slot_id).with_for_update()
        ).scalar_one_or_none()
        if not slot:
            raise HTTPException(status_code=404, detail="Slot not found")
        if slot.interviewer_id != interviewer_id:
            raise HTTPException(status_code=403, detail="Slot belongs to another interviewer")
        slot.status = SlotStatus.BLOCKED
        slot.block_reason = reason
        slot.version += 1
        db.commit()
        db.refresh(slot)
        return slot

    if start_at_utc is None or end_at_utc is None:
        raise HTTPException(status_code=400, detail="Provide slot_id or start_at_utc/end_at_utc")

    s_utc = _normalize_utc(start_at_utc)
    e_utc = _normalize_utc(end_at_utc)
    dur = int((e_utc - s_utc).total_seconds() // 60)

    overlapping = (
        db.execute(
            select(InterviewSlot)
            .where(
                InterviewSlot.interviewer_id == interviewer_id,
                InterviewSlot.start_at_utc < e_utc,
                InterviewSlot.end_at_utc > s_utc,
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )

    exact = next(
        (sl for sl in overlapping if sl.start_at_utc == s_utc and sl.end_at_utc == e_utc),
        None,
    )
    for sl in overlapping:
        sl.status = SlotStatus.BLOCKED
        sl.block_reason = reason
        sl.version += 1

    if not exact:
        exact = InterviewSlot(
            interviewer_id=interviewer_id,
            availability_id=None,
            start_at_utc=s_utc,
            end_at_utc=e_utc,
            duration_minutes=dur if dur > 0 else 60,
            status=SlotStatus.BLOCKED,
            block_reason=reason,
            version=1,
        )
        db.add(exact)

    db.commit()
    db.refresh(exact)
    return exact


def setup_panel_demo_scenario(db: Session) -> dict:
    """
    Create or reset a repeatable 3-interviewer 60-minute Panel Interview demo scenario
    for candidate Rahul Sharma without disturbing unrelated production records.
    """
    settings = get_settings()
    today = ist_today()
    now = utc_now()

    recruiter = db.execute(select(Recruiter).order_by(Recruiter.id).limit(1)).scalar_one_or_none()
    if not recruiter:
        raise HTTPException(status_code=400, detail="No recruiter found in database")

    job_role = db.execute(select(JobRole).order_by(JobRole.id).limit(1)).scalar_one_or_none()
    if not job_role:
        raise HTTPException(status_code=400, detail="No job role found in database")

    interviewers = (
        db.execute(select(Interviewer).options(joinedload(Interviewer.user)).order_by(Interviewer.id))
        .unique()
        .scalars()
        .all()
    )
    if len(interviewers) < 3:
        raise HTTPException(status_code=400, detail="At least 3 interviewers are required")

    # Select 3 interviewers dynamically (Technical, HR/Frontend, Project Manager/Architect)
    iv1, iv2, iv3 = interviewers[0], interviewers[1], interviewers[min(4, len(interviewers) - 1)]
    if iv3.id in {iv1.id, iv2.id}:
        iv3 = interviewers[2]
    panel_ivs = [iv1, iv2, iv3]
    panel_ids = [iv.id for iv in panel_ivs]

    # Clean up previous Rahul Sharma demo interviews, tokens, and demo slots cleanly
    rahul_email = "rahul.sharma@candidates.interviewflow.dev"
    rahul = db.execute(select(Candidate).where(Candidate.email == rahul_email)).scalar_one_or_none()
    if rahul:
        old_ivs = db.execute(select(Interview).where(Interview.candidate_id == rahul.id)).scalars().all()
        for old_iv in old_ivs:
            for part in old_iv.participants:
                if part.slot_id:
                    sl = db.get(InterviewSlot, part.slot_id)
                    if sl and sl.status == SlotStatus.BOOKED:
                        sl.status = SlotStatus.AVAILABLE
                        sl.block_reason = None
            db.delete(old_iv)
        db.execute(delete(BookingToken).where(BookingToken.candidate_id == rahul.id))
        rahul.stage = CandidateStage.INVITED
        rahul.assigned_interviewer_id = iv1.id
        rahul.is_archived = False
        db.flush()
    else:
        rahul_user = db.execute(select(User).where(User.email == rahul_email)).scalar_one_or_none()
        if not rahul_user:
            rahul_user = User(
                email=rahul_email,
                full_name="Rahul Sharma",
                password_hash=hash_password("Candidate123!"),
                role=UserRole.CANDIDATE,
                is_active=True,
                timezone="Asia/Kolkata",
            )
            db.add(rahul_user)
            db.flush()
        rahul = Candidate(
            user_id=rahul_user.id,
            full_name="Rahul Sharma",
            email=rahul_email,
            phone="+91-98111-77001",
            job_role_id=job_role.id,
            recruiter_id=recruiter.id,
            assigned_interviewer_id=iv1.id,
            notes="IMS Hackathon 2026 Panel Interview Demo Candidate (60 min, 3 Interviewers).",
            stage=CandidateStage.INVITED,
            is_archived=False,
        )
        db.add(rahul)
        db.flush()

    # Ensure clean demo availability windows on (today + 8 days) and (today + 9 days)
    # far enough out to avoid existing seed windows, with clear non-overlapping + common hours:
    # Day 1 (today + 8):
    #   iv1: 13:00-15:00 (2-3 PM common, 1-2 PM solo)
    #   iv2: 14:00-16:00 (2-3 PM common, 3-4 PM solo)
    #   iv3: 14:00-15:00 (2-3 PM common)
    #   => ONLY common 60m slot on Day 1 is 2:00 PM - 3:00 PM IST!
    # Day 2 (today + 9):
    #   iv1, iv2, iv3 all have 11:00-12:00 IST => backup common slot 11:00 AM - 12:00 PM IST!
    day1 = today + timedelta(days=8)
    day2 = today + timedelta(days=9)

    demo_windows = {
        iv1.id: [(day1, time(13, 0), time(15, 0)), (day2, time(11, 0), time(12, 0))],
        iv2.id: [(day1, time(14, 0), time(16, 0)), (day2, time(11, 0), time(12, 0))],
        iv3.id: [(day1, time(14, 0), time(15, 0)), (day2, time(11, 0), time(12, 0))],
    }

    for iid in panel_ids:
        for target_d in (day1, day2):
            day_start_utc = ist_date_time_to_utc(target_d, time(0, 0))
            day_end_utc = ist_date_time_to_utc(target_d, time(23, 59, 59))
            db.execute(
                delete(InterviewSlot).where(
                    InterviewSlot.interviewer_id == iid,
                    InterviewSlot.start_at_utc >= day_start_utc,
                    InterviewSlot.start_at_utc <= day_end_utc,
                )
            )
            db.execute(
                delete(Availability).where(
                    Availability.interviewer_id == iid,
                    Availability.availability_type == AvailabilityType.ONE_TIME,
                    Availability.specific_date == target_d,
                )
            )
        db.flush()

        for target_d, st, et in demo_windows[iid]:
            # Check no recurring overlap on target_d; if recurring overlaps, deactivate for demo day or use unique window
            # Actually check if a recurring rule overlaps on that day:
            recurring_hits = (
                db.execute(
                    select(Availability).where(
                        Availability.interviewer_id == iid,
                        Availability.availability_type == AvailabilityType.RECURRING,
                        Availability.day_of_week == target_d.weekday(),
                        Availability.is_active.is_(True),
                    )
                )
                .scalars()
                .all()
            )
            for rec_av in recurring_hits:
                if rec_av.start_time < et and st < rec_av.end_time:
                    # Trim recurring effective_until if it collides on that specific demo day
                    rec_av.effective_until = min(
                        rec_av.effective_until or target_d - timedelta(days=1),
                        target_d - timedelta(days=1),
                    )

            av = Availability(
                interviewer_id=iid,
                availability_type=AvailabilityType.ONE_TIME,
                specific_date=target_d,
                start_time=st,
                end_time=et,
                duration_minutes=60,
                buffer_minutes=0,
                is_active=True,
            )
            db.add(av)
            db.flush()
            _generate_slots_for_availability(db, av, days_ahead=14)

    demo_token_str = "demo-panel-rahul-60m"
    bt = BookingToken(
        token=demo_token_str,
        candidate_id=rahul.id,
        interviewer_id=iv1.id,
        panel_interviewer_ids=[iv2.id, iv3.id],
        job_role_id=job_role.id,
        interview_type=InterviewType.PANEL,
        duration_minutes=60,
        expires_at_utc=now + timedelta(days=14),
    )
    db.add(bt)
    db.commit()

    common = compute_common_slots(db, panel_ids, duration_minutes=60, days_ahead=14)
    return {
        "candidate_id": rahul.id,
        "candidate_name": rahul.full_name,
        "candidate_email": rahul.email,
        "booking_token": demo_token_str,
        "booking_url": f"{settings.BASE_URL.rstrip('/')}/book/{demo_token_str}",
        "interviewer_ids": panel_ids,
        "interviewer_names": [iv.user.full_name for iv in panel_ivs if iv.user],
        "duration_minutes": 60,
        "common_slots_count": len(common),
        "common_slots": [s.model_dump() for s in common],
    }
