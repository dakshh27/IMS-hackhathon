"""Tests for 3-interviewer panel scheduling, unavailability conflict detection, safe rescheduling, concurrency, and .ics emails."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
import threading

from fastapi.testclient import TestClient
from icalendar import Calendar
from sqlalchemy import delete, select

from app.main import create_app
from app.models import (
    Availability,
    AvailabilityType,
    Candidate,
    Interview,
    InterviewParticipant,
    InterviewSlot,
    InterviewStatus,
    Interviewer,
    JobRole,
    Recruiter,
    SlotStatus,
    User,
    UserRole,
)
from app.security.password import hash_password
from app.services.email_service import CAPTURED_EMAILS, clear_captured_emails
from app.utils.timezone import ist_date_time_to_utc, ist_today
from tests.conftest import login_as


def next_ist_dates(count: int):
    today = ist_today()
    return [today + timedelta(days=i + 1) for i in range(count)]


def _add_third_interviewer(db_session, *, full_name: str = "Vikram Rao (PM)", email: str = "vikram.rao@interviewflow.dev") -> Interviewer:
    """Create a 3rd interviewer user cleanly without hardcoding seed assumptions."""
    user = User(
        email=email,
        full_name=full_name,
        password_hash=hash_password("Interviewer123!"),
        role=UserRole.INTERVIEWER,
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    iv = Interviewer(
        user_id=user.id,
        title="Engineering Project Manager",
        department="Engineering",
        default_duration_minutes=60,
    )
    db_session.add(iv)
    db_session.commit()
    db_session.refresh(iv)
    return iv


def _clear_and_set_one_time_avail(db_session, interviewer_id: int, date_obj, start_t: time, end_t: time, duration: int = 60):
    db_session.execute(delete(InterviewSlot).where(InterviewSlot.interviewer_id == interviewer_id))
    db_session.execute(delete(Availability).where(Availability.interviewer_id == interviewer_id))
    db_session.flush()
    av = Availability(
        interviewer_id=interviewer_id,
        availability_type=AvailabilityType.ONE_TIME,
        specific_date=date_obj,
        start_time=start_t,
        end_time=end_t,
        duration_minutes=duration,
        buffer_minutes=0,
        is_active=True,
    )
    db_session.add(av)
    db_session.commit()
    return av


def _append_one_time_avail(db_session, interviewer_id: int, date_obj, start_t: time, end_t: time, duration: int = 60):
    av = Availability(
        interviewer_id=interviewer_id,
        availability_type=AvailabilityType.ONE_TIME,
        specific_date=date_obj,
        start_time=start_t,
        end_time=end_t,
        duration_minutes=duration,
        buffer_minutes=0,
        is_active=True,
    )
    db_session.add(av)
    db_session.commit()
    return av


def test_common_slots_found_across_three_interviewers_and_unavailable_excluded(client, db_session):
    """Covers Scenarios 1, 2, 3, and 4:
    1. All three interviewers have a common slot.
    2. No common slot exists.
    3. One interviewer is unavailable.
    4. Candidate cannot see slots where one interviewer is busy.
    """
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    d1, d2 = next_ist_dates(2)
    iv3 = _add_third_interviewer(db_session)

    # Clear all 3 and give non-overlapping windows first -> Scenario 2: No common slot exists
    _clear_and_set_one_time_avail(db_session, 1, d1, time(9, 0), time(10, 0), 60)
    _clear_and_set_one_time_avail(db_session, 2, d1, time(10, 0), time(11, 0), 60)
    _clear_and_set_one_time_avail(db_session, iv3.id, d1, time(11, 0), time(12, 0), 60)

    none_res = client.get(
        f"/api/panel-interviews/common-slots?interviewer_ids=1,2,{iv3.id}&duration_minutes=60",
        headers=rec_headers,
    )
    assert none_res.status_code == 200
    assert none_res.json() == []

    # Now make all 3 free at d1 14:00-15:00 IST, plus iv1+iv2 also free at d1 16:00-17:00 IST while iv3 is unavailable (not free)
    # Also make all 3 free at d2 11:00-12:00 IST, but block iv2 on d2 11:00-12:00 IST later.
    _clear_and_set_one_time_avail(db_session, 1, d1, time(14, 0), time(17, 0), 60)
    _clear_and_set_one_time_avail(db_session, 2, d1, time(14, 0), time(17, 0), 60)
    _clear_and_set_one_time_avail(db_session, iv3.id, d1, time(14, 0), time(15, 0), 60)

    _append_one_time_avail(db_session, 1, d2, time(11, 0), time(12, 0), 60)
    _append_one_time_avail(db_session, 2, d2, time(11, 0), time(12, 0), 60)
    _append_one_time_avail(db_session, iv3.id, d2, time(11, 0), time(12, 0), 60)

    # Mark d2 11:00-12:00 IST as busy/blocked for interviewer 2 -> Scenario 3 & 4
    busy_start = ist_date_time_to_utc(d2, time(11, 0))
    busy_end = ist_date_time_to_utc(d2, time(12, 0))
    db_session.add(
        InterviewSlot(
            interviewer_id=2,
            start_at_utc=busy_start,
            end_at_utc=busy_end,
            duration_minutes=60,
            status=SlotStatus.BOOKED,
            block_reason="Existing 1:1 interview",
        )
    )
    db_session.commit()

    # Recruiter checks common slots -> ONLY d1 14:00-15:00 IST should remain
    common_res = client.get(
        f"/api/panel-interviews/common-slots?interviewer_ids=1,2,{iv3.id}&duration_minutes=60",
        headers=rec_headers,
    )
    assert common_res.status_code == 200
    slots = common_res.json()
    assert len(slots) == 1
    assert slots[0]["date_ist"] == d1.isoformat()
    assert slots[0]["time_range_ist"] == "02:00 PM – 03:00 PM IST"

    # Candidate booking link must NOT expose d1 15:00/16:00 (iv3 unavailable) or d2 11:00 (iv2 busy)
    cand_res = client.post(
        "/api/candidates",
        headers=rec_headers,
        json={
            "full_name": "Rahul Panel Test",
            "email": "rahul.panel.test@candidates.interviewflow.dev",
            "job_role_id": 1,
            "assigned_interviewer_id": 1,
        },
    )
    assert cand_res.status_code == 201
    cand_id = cand_res.json()["id"]

    inv_res = client.post(
        "/api/panel-interviews/invite",
        headers=rec_headers,
        json={
            "candidate_id": cand_id,
            "interviewer_ids": [1, 2, iv3.id],
            "duration_minutes": 60,
            "interview_type": "panel",
        },
    )
    assert inv_res.status_code == 201
    token = inv_res.json()["token"]

    pub_ctx = client.get(f"/api/public/book/{token}").json()
    pub_slots = pub_ctx["available_slots"]
    assert len(pub_slots) == 1
    assert pub_slots[0]["date_ist"] == d1.isoformat()
    assert pub_slots[0]["time_range_ist"] == "02:00 PM – 03:00 PM IST"
    assert pub_slots[0]["is_panel_common"] is True


def test_full_panel_demo_lifecycle_book_unavailable_reschedule_and_emails(client, db_session):
    """Covers Scenarios 5, 6, 7, 8, 9, 10, 11, and 13:
    5. Initial panel booking succeeds.
    6. All three interviewers are reserved together.
    7. One interviewer becomes unavailable after booking.
    8. System finds a new common slot.
    9. Rescheduling releases the old slot.
    10. Rescheduling reserves the new slot for all three interviewers.
    11. A conflicting booking is rejected.
    13. Updated invitations (.ics + emails) are generated for all 4 participants.
    """
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")

    # Stage A setup via repeatable demo endpoint
    setup_res = client.post("/api/panel-interviews/demo-setup", headers=rec_headers)
    assert setup_res.status_code == 200, setup_res.text
    demo = setup_res.json()
    assert demo["candidate_name"] == "Rahul Sharma"
    assert len(demo["interviewer_ids"]) == 3
    assert demo["common_slots_count"] >= 2

    token = demo["booking_token"]
    ctx = client.get(f"/api/public/book/{token}").json()
    slot_a = ctx["available_slots"][0]
    slot_b = ctx["available_slots"][1]
    assert slot_a["duration_minutes"] == 60
    assert slot_a["is_panel_common"] is True
    assert len(slot_a["panel_interviewer_names"]) == 3

    clear_captured_emails()

    # 5. Initial panel booking by candidate
    book_res = client.post(
        f"/api/public/book/{token}/confirm",
        json={"slot_id": slot_a["slot_id"], "start_at_utc": slot_a["start_at_utc"], "notes": "Excited for the panel!"},
    )
    assert book_res.status_code == 200, book_res.text
    iv = book_res.json()
    iv_id = iv["id"]
    assert iv["status"] == "scheduled"
    assert len(iv["participants"]) == 3
    assert iv["needs_reschedule"] is False

    # 6. All 3 interviewers have reserved BOOKED slots at slot_a
    orig_start = datetime.fromisoformat(iv["scheduled_start_utc"].replace("Z", "+00:00")).replace(tzinfo=None)
    reserved_slots = db_session.execute(
        select(InterviewSlot).where(
            InterviewSlot.interviewer_id.in_(demo["interviewer_ids"]),
            InterviewSlot.start_at_utc == orig_start,
            InterviewSlot.status == SlotStatus.BOOKED,
        )
    ).scalars().all()
    assert len(reserved_slots) == 3
    old_slot_ids_by_iv = {s.interviewer_id: s.id for s in reserved_slots}

    # Initial booking emails + .ics sent to all 4 participants (candidate + 3 interviewers)
    sent_recipients = {e["to"] for e in CAPTURED_EMAILS}
    assert demo["candidate_email"] in sent_recipients
    assert len(sent_recipients) == 4
    for e in CAPTURED_EMAILS:
        assert "Interview Confirmed:" in e["subject"]
        assert "Status: Scheduled" in e["text"]
        assert "Duration: 60 minutes" in e["text"]
        assert "Rahul Sharma" in e["text"]
        for iv_name in demo["interviewer_names"]:
            assert iv_name in e["text"]
        assert e["ics"] is not None

    # 11. A conflicting booking for another candidate at the SAME time on any one of the 3 interviewers must be rejected (409)
    c2_res = client.post(
        "/api/candidates",
        headers=rec_headers,
        json={
            "full_name": "Conflict Candidate",
            "email": "conflict.cand@candidates.interviewflow.dev",
            "job_role_id": 1,
            "assigned_interviewer_id": demo["interviewer_ids"][1],
        },
    )
    c2_id = c2_res.json()["id"]
    conflict_book = client.post(
        "/api/panel-interviews/book",
        headers=rec_headers,
        json={
            "candidate_id": c2_id,
            "interviewer_ids": demo["interviewer_ids"],
            "start_at_utc": slot_a["start_at_utc"],
            "duration_minutes": 60,
            "interview_type": "panel",
        },
    )
    assert conflict_book.status_code == 409

    # Stage B: Interviewer 2 becomes unavailable at original time!
    unavail_iv_id = demo["interviewer_ids"][1]
    mark_res = client.post(
        f"/api/panel-interviews/{iv_id}/mark-unavailable",
        headers=rec_headers,
        json={"interviewer_id": unavail_iv_id, "reason": "Urgent executive review meeting"},
    )
    assert mark_res.status_code == 200, mark_res.text
    status_out = mark_res.json()
    # 7. Must detect original booking can no longer proceed
    assert status_out["needs_reschedule"] is True
    assert len(status_out["unavailable_interviewers"]) == 1
    assert status_out["unavailable_interviewers"][0]["interviewer_id"] == unavail_iv_id

    # Original time must also no longer show as valid common slot for that panel!
    new_common_res = client.get(
        f"/api/panel-interviews/{iv_id}/common-slots?days_ahead=14",
        headers=rec_headers,
    )
    assert new_common_res.status_code == 200
    new_common = new_common_res.json()
    # 8. System finds new common slot(s), excluding original blocked time
    assert len(new_common) >= 1
    assert all(s["start_at_utc"] != slot_a["start_at_utc"] for s in new_common)
    chosen_new_slot = new_common[0]
    assert chosen_new_slot["start_at_utc"] == slot_b["start_at_utc"]

    clear_captured_emails()

    # Stage D: Complete transactional rescheduling to new common slot
    resch_res = client.post(
        f"/api/panel-interviews/{iv_id}/reschedule",
        headers=rec_headers,
        json={
            "new_start_at_utc": chosen_new_slot["start_at_utc"],
            "reason": "Interviewer 2 had urgent meeting conflict",
        },
    )
    assert resch_res.status_code == 200, resch_res.text
    updated_iv = resch_res.json()
    assert updated_iv["id"] == iv_id  # same interview record updated, not duplicated
    assert updated_iv["status"] == "rescheduled"
    assert updated_iv["ics_sequence"] == 1
    assert updated_iv["needs_reschedule"] is False
    assert len(updated_iv["participants"]) == 3
    assert len(updated_iv["rescheduling_history"]) == 1

    # 9. Old slots released: available for the 2 remaining interviewers, and stays BLOCKED for the unavailable interviewer!
    db_session.expire_all()
    for iv_member_id, old_s_id in old_slot_ids_by_iv.items():
        old_slot = db_session.get(InterviewSlot, old_s_id)
        if iv_member_id == unavail_iv_id:
            assert old_slot.status == SlotStatus.BLOCKED
        else:
            assert old_slot.status == SlotStatus.AVAILABLE

    # 10. New slot is reserved (BOOKED) for ALL 3 interviewers simultaneously
    new_start = datetime.fromisoformat(updated_iv["scheduled_start_utc"].replace("Z", "+00:00")).replace(tzinfo=None)
    new_reserved = db_session.execute(
        select(InterviewSlot).where(
            InterviewSlot.interviewer_id.in_(demo["interviewer_ids"]),
            InterviewSlot.start_at_utc == new_start,
            InterviewSlot.status == SlotStatus.BOOKED,
        )
    ).scalars().all()
    assert len(new_reserved) == 3

    # 13. Updated invitations (.ics with SEQUENCE=1 & METHOD=REQUEST) and detailed emails sent to all 4 participants
    resch_recipients = {e["to"] for e in CAPTURED_EMAILS}
    assert len(resch_recipients) == 4
    assert demo["candidate_email"] in resch_recipients
    for e in CAPTURED_EMAILS:
        assert "Interview Rescheduled" in e["subject"]
        assert "Updated Status: Rescheduled" in e["text"]
        assert "Previous Date & Time:" in e["text"]
        assert "New Date:" in e["text"]
        assert "New Time:" in e["text"]
        assert "Duration: 60 minutes" in e["text"]
        assert "Reason: Interviewer 2 had urgent meeting conflict" in e["text"]
        for iv_name in demo["interviewer_names"]:
            assert iv_name in e["text"]
        assert e["ics"] is not None
        cal = Calendar.from_ical(e["ics"])
        assert str(cal.get("METHOD")) == "REQUEST"
        vev = [c for c in cal.walk() if c.name == "VEVENT"][0]
        assert str(vev.get("UID")) == updated_iv["uid"]
        assert int(vev.get("SEQUENCE")) == 1


def test_simultaneous_panel_booking_attempts_prevent_double_booking(client, db_session):
    """Scenario 12: Two (or more) simultaneous panel booking attempts cannot double-book."""
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    iv3 = _add_third_interviewer(db_session, full_name="Karan Mehta (PM)", email="karan.pm@interviewflow.dev")
    (d1,) = next_ist_dates(1)
    for iv_id in (1, 2, iv3.id):
        _clear_and_set_one_time_avail(db_session, iv_id, d1, time(10, 0), time(11, 0), 60)

    tokens = []
    race_cand_ids = []
    for idx in range(3):
        c_res = client.post(
            "/api/candidates",
            headers=rec_headers,
            json={
                "full_name": f"Panel Racer {idx}",
                "email": f"panel.racer.{idx}@candidates.interviewflow.dev",
                "job_role_id": 1,
                "assigned_interviewer_id": 1,
            },
        )
        assert c_res.status_code == 201
        cid = c_res.json()["id"]
        race_cand_ids.append(cid)
        t_res = client.post(
            "/api/panel-interviews/invite",
            headers=rec_headers,
            json={
                "candidate_id": cid,
                "interviewer_ids": [1, 2, iv3.id],
                "duration_minutes": 60,
                "interview_type": "panel",
            },
        )
        assert t_res.status_code == 201
        tokens.append(t_res.json()["token"])

    ctx = client.get(f"/api/public/book/{tokens[0]}").json()
    target_start = ctx["available_slots"][0]["start_at_utc"]

    app = create_app()
    barrier = threading.Barrier(len(tokens))

    def try_book(tok: str) -> int:
        with TestClient(app) as local_client:
            barrier.wait()
            resp = local_client.post(
                f"/api/public/book/{tok}/confirm",
                json={"start_at_utc": target_start},
            )
            return resp.status_code

    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        statuses = list(pool.map(try_book, tokens))

    assert statuses.count(200) == 1, f"Expected strictly 1 winner, got {statuses}"
    assert statuses.count(409) == len(tokens) - 1, f"Expected 409 conflicts, got {statuses}"

    db_session.expire_all()
    race_interviews = db_session.execute(
        select(Interview).where(
            Interview.candidate_id.in_(race_cand_ids),
            Interview.status == InterviewStatus.SCHEDULED,
        )
    ).scalars().all()
    assert len(race_interviews) == 1


def test_failed_panel_reschedule_rolls_back_without_corrupting_original_booking(client, db_session):
    """Scenario 14: If rescheduling fails (e.g., 1 of the 3 interviewers is unavailable at the requested target slot),
    the transaction rolls back and preserves the original booking completely intact."""
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    setup_res = client.post("/api/panel-interviews/demo-setup", headers=rec_headers)
    assert setup_res.status_code == 200
    demo = setup_res.json()

    ctx = client.get(f"/api/public/book/{demo['booking_token']}").json()
    slot_a = ctx["available_slots"][0]
    slot_b = ctx["available_slots"][1]

    # Book initial panel at slot_a
    book_res = client.post(
        f"/api/public/book/{demo['booking_token']}/confirm",
        json={"start_at_utc": slot_a["start_at_utc"]},
    )
    assert book_res.status_code == 200
    iv_before = book_res.json()
    iv_id = iv_before["id"]

    # Make interviewer 3 busy/blocked specifically at slot_b
    target_b_start = datetime.fromisoformat(slot_b["start_at_utc"].replace("Z", "+00:00")).replace(tzinfo=None)
    target_b_end = target_b_start + timedelta(minutes=60)
    db_session.add(
        InterviewSlot(
            interviewer_id=demo["interviewer_ids"][2],
            start_at_utc=target_b_start,
            end_at_utc=target_b_end,
            duration_minutes=60,
            status=SlotStatus.BLOCKED,
            block_reason="Pre-existing conflict on target reschedule slot",
        )
    )
    db_session.commit()

    # Attempt to reschedule to slot_b -> MUST FAIL with 409 Conflict
    fail_res = client.post(
        f"/api/panel-interviews/{iv_id}/reschedule",
        headers=rec_headers,
        json={"new_start_at_utc": slot_b["start_at_utc"], "reason": "Should fail safely"},
    )
    assert fail_res.status_code == 409

    # Verify original interview & all 3 original slot reservations remain untouched!
    db_session.expire_all()
    iv_after = client.get(f"/api/interviews/{iv_id}", headers=rec_headers).json()
    assert iv_after["status"] == "scheduled"
    assert iv_after["scheduled_start_utc"] == iv_before["scheduled_start_utc"]
    assert iv_after["ics_sequence"] == 0
    assert len(iv_after["rescheduling_history"]) == 0
    assert [p["slot_id"] for p in iv_after["participants"]] == [p["slot_id"] for p in iv_before["participants"]]

    orig_start = datetime.fromisoformat(iv_before["scheduled_start_utc"].replace("Z", "+00:00")).replace(tzinfo=None)
    booked_count = len(
        db_session.execute(
            select(InterviewSlot).where(
                InterviewSlot.interviewer_id.in_(demo["interviewer_ids"]),
                InterviewSlot.start_at_utc == orig_start,
                InterviewSlot.status == SlotStatus.BOOKED,
            )
        ).scalars().all()
    )
    assert booked_count == 3
