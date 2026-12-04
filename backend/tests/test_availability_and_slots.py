"""Tests for interviewer availability creation, overlap prevention, and slot generation."""

from datetime import timedelta

from app.utils.timezone import ist_today
from tests.conftest import login_as


def test_create_one_time_and_recurring_availability_and_slot_generation(client):
    iv_headers = login_as(client, "arjun.nair@interviewflow.dev", "Interviewer123!")
    target_date = (ist_today() + timedelta(days=10)).isoformat()

    # Create a 2-hour one-time window with 30-min duration -> should generate 4 slots
    res = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "one_time",
            "specific_date": target_date,
            "start_time": "17:30:00",
            "end_time": "19:30:00",
            "duration_minutes": 30,
            "buffer_minutes": 0,
        },
    )
    assert res.status_code == 201, res.text
    avail = res.json()
    assert avail["slot_count"] == 4

    # Overlapping one-time window on same date must fail with 409
    overlap = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "one_time",
            "specific_date": target_date,
            "start_time": "18:00:00",
            "end_time": "19:00:00",
            "duration_minutes": 30,
        },
    )
    assert overlap.status_code == 409

    # Edit availability duration to 60 min -> slots regenerate to 2 slots
    upd = client.put(
        f"/api/availability/{avail['id']}",
        headers=iv_headers,
        json={"duration_minutes": 60},
    )
    assert upd.status_code == 200
    assert upd.json()["slot_count"] == 2

    # Delete availability
    d_res = client.delete(f"/api/availability/{avail['id']}", headers=iv_headers)
    assert d_res.status_code == 204


def test_invalid_duration_and_time_range_rejected(client):
    iv_headers = login_as(client, "priya.iyer@interviewflow.dev", "Interviewer123!")
    target_date = (ist_today() + timedelta(days=11)).isoformat()

    # Invalid duration (e.g., 25 min)
    bad_dur = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "one_time",
            "specific_date": target_date,
            "start_time": "10:00:00",
            "end_time": "11:00:00",
            "duration_minutes": 25,
        },
    )
    assert bad_dur.status_code == 422

    # End time before start time
    bad_range = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "one_time",
            "specific_date": target_date,
            "start_time": "14:00:00",
            "end_time": "12:00:00",
            "duration_minutes": 30,
        },
    )
    assert bad_range.status_code == 422


def test_recurring_vs_one_time_overlap_prevented(client):
    iv_headers = login_as(client, "kabir.verma@interviewflow.dev", "Interviewer123!")
    future_date = ist_today() + timedelta(days=12)
    weekday = future_date.weekday()

    # Add recurring block 19:00 - 20:00 IST on that weekday
    rec = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "recurring",
            "day_of_week": weekday,
            "start_time": "19:00:00",
            "end_time": "20:00:00",
            "duration_minutes": 60,
        },
    )
    assert rec.status_code == 201, rec.text

    # Trying to add an overlapping one-time block on future_date (same weekday) must fail
    one = client.post(
        "/api/availability",
        headers=iv_headers,
        json={
            "availability_type": "one_time",
            "specific_date": future_date.isoformat(),
            "start_time": "19:00:00",
            "end_time": "20:00:00",
            "duration_minutes": 60,
        },
    )
    assert one.status_code == 409
