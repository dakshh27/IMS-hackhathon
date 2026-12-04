"""Tests for unique booking links, self-service booking, concurrency double-booking prevention, reschedule, and cancel."""

from concurrent.futures import ThreadPoolExecutor
import threading

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import Interview, InterviewSlot, SlotStatus
from tests.conftest import login_as


def test_unique_booking_link_flow_and_reschedule_cancel(client):
    # Meera Krishnan has demo-book-meera-frontend seeded
    ctx_res = client.get("/api/public/book/demo-book-meera-frontend")
    assert ctx_res.status_code == 200
    ctx = ctx_res.json()
    assert ctx["candidate_name"] == "Meera Krishnan"
    assert ctx["is_booked"] is False
    assert len(ctx["available_slots"]) >= 2

    slot_1 = ctx["available_slots"][0]["slot_id"]
    slot_2 = ctx["available_slots"][1]["slot_id"]

    # Confirm booking
    book_res = client.post(
        "/api/public/book/demo-book-meera-frontend/confirm",
        json={"slot_id": slot_1, "notes": "Looking forward to chatting!"},
    )
    assert book_res.status_code == 200, book_res.text
    iv = book_res.json()
    assert iv["status"] == "scheduled"
    assert iv["slot_id"] == slot_1

    # Re-using the same token to confirm again must be rejected (409)
    dup_res = client.post(
        "/api/public/book/demo-book-meera-frontend/confirm",
        json={"slot_id": slot_2},
    )
    assert dup_res.status_code == 409

    # Candidate self-service reschedule to slot_2
    resch_res = client.post(
        "/api/public/book/demo-book-meera-frontend/reschedule",
        json={"new_slot_id": slot_2, "reason": "Need afternoon slot"},
    )
    assert resch_res.status_code == 200, resch_res.text
    resch_iv = resch_res.json()
    assert resch_iv["status"] == "rescheduled"
    assert resch_iv["slot_id"] == slot_2
    assert resch_iv["ics_sequence"] == 1
    assert len(resch_iv["rescheduling_history"]) == 1

    # Candidate self-service cancel
    cancel_res = client.post(
        "/api/public/book/demo-book-meera-frontend/cancel",
        json={"reason": "Accepted another offer"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"
    assert cancel_res.json()["ics_sequence"] == 2


def test_simultaneous_booking_attempts_prevent_double_booking(client, db_session):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")

    # Create 4 candidates assigned to the same interviewer (Arjun Nair, id=1)
    tokens = []
    for idx in range(4):
        c_res = client.post(
            "/api/candidates",
            headers=rec_headers,
            json={
                "full_name": f"Race Candidate {idx}",
                "email": f"race.cand.{idx}@candidates.interviewflow.dev",
                "job_role_id": 1,
                "assigned_interviewer_id": 1,
            },
        )
        assert c_res.status_code == 201, c_res.text
        cand_id = c_res.json()["id"]

        t_res = client.post(
            f"/api/candidates/{cand_id}/booking-token",
            headers=rec_headers,
            json={
                "interviewer_id": 1,
                "duration_minutes": 45,
                "interview_type": "technical",
            },
        )
        assert t_res.status_code == 201, t_res.text
        tokens.append(t_res.json()["token"])

    # Pick one shared available slot from the first token's context
    ctx = client.get(f"/api/public/book/{tokens[0]}").json()
    target_slot_id = ctx["available_slots"][0]["slot_id"]

    # Launch 4 concurrent threads synchronized at a Barrier hitting the exact same slot
    app = create_app()
    barrier = threading.Barrier(len(tokens))

    def attempt_booking(tok: str) -> int:
        with TestClient(app) as local_client:
            barrier.wait()
            resp = local_client.post(
                f"/api/public/book/{tok}/confirm",
                json={"slot_id": target_slot_id},
            )
            return resp.status_code

    with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
        statuses = list(pool.map(attempt_booking, tokens))

    # Strictly ONE booking succeeds (200), all others MUST fail with 409 Conflict
    assert statuses.count(200) == 1, f"Expected exactly 1 winner, got {statuses}"
    assert statuses.count(409) == len(tokens) - 1, f"Expected 409 conflicts, got {statuses}"

    # Verify DB state: slot is BOOKED and only 1 active interview holds that slot
    db_session.expire_all()
    slot = db_session.get(InterviewSlot, target_slot_id)
    assert slot.status == SlotStatus.BOOKED

    interviews_for_slot = (
        db_session.execute(select(Interview).where(Interview.slot_id == target_slot_id))
        .scalars()
        .all()
    )
    assert len(interviews_for_slot) == 1
