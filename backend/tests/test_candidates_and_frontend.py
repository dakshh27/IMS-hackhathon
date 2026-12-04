"""Tests for candidate CRUD, panel interview slot filtering, and frontend page serving."""

from tests.conftest import login_as


def test_candidate_crud_and_archive(client):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")

    # Create candidate
    c_res = client.post(
        "/api/candidates",
        headers=rec_headers,
        json={
            "full_name": "Kriti Sharma",
            "email": "kriti.sharma@candidates.interviewflow.dev",
            "phone": "+91-99111-33333",
            "job_role_id": 1,
            "assigned_interviewer_id": 1,
            "notes": "Referred by engineering lead",
        },
    )
    assert c_res.status_code == 201, c_res.text
    cand = c_res.json()
    assert cand["stage"] == "new"

    # Update candidate
    upd_res = client.put(
        f"/api/candidates/{cand['id']}",
        headers=rec_headers,
        json={"notes": "Fast-tracked", "stage": "invited"},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["notes"] == "Fast-tracked"
    assert upd_res.json()["stage"] == "invited"

    # Archive candidate
    arch_res = client.delete(f"/api/candidates/{cand['id']}", headers=rec_headers)
    assert arch_res.status_code == 200

    # Archived candidate hidden by default, shown when include_archived=true
    active_list = client.get("/api/candidates", headers=rec_headers).json()
    assert all(c["id"] != cand["id"] for c in active_list)

    all_list = client.get("/api/candidates?include_archived=true", headers=rec_headers).json()
    assert any(c["id"] == cand["id"] and c["is_archived"] is True for c in all_list)

    # Permanently delete archived candidate
    del_res = client.delete(f"/api/candidates/{cand['id']}?permanent=true", headers=rec_headers)
    assert del_res.status_code == 200
    after_del = client.get("/api/candidates?include_archived=true", headers=rec_headers).json()
    assert all(c["id"] != cand["id"] for c in after_del)


def test_panel_interview_booking_creates_multiple_participants(client):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")

    # Create candidate and generate panel booking token (primary=1, panel=[5])
    c_res = client.post(
        "/api/candidates",
        headers=rec_headers,
        json={
            "full_name": "Panel Candidate",
            "email": "panel.cand@candidates.interviewflow.dev",
            "job_role_id": 1,
            "assigned_interviewer_id": 1,
        },
    )
    cand_id = c_res.json()["id"]

    tok_res = client.post(
        f"/api/candidates/{cand_id}/booking-token",
        headers=rec_headers,
        json={
            "interviewer_id": 1,
            "panel_interviewer_ids": [5],
            "duration_minutes": 45,
            "interview_type": "panel",
        },
    )
    assert tok_res.status_code == 201
    token = tok_res.json()["token"]

    ctx = client.get(f"/api/public/book/{token}").json()
    assert len(ctx["panel_interviewers"]) == 1
    slot_id = ctx["available_slots"][0]["slot_id"]

    book_res = client.post(
        f"/api/public/book/{token}/confirm",
        json={"slot_id": slot_id},
    )
    assert book_res.status_code == 200
    iv = book_res.json()
    assert len(iv["participants"]) == 2
    assert iv["expected_feedback_count"] == 2


def test_frontend_pages_served_cleanly(client):
    for path in [
        "/",
        "/login",
        "/recruiter",
        "/interviewer",
        "/candidate",
        "/hiring-manager",
        "/inbox",
        "/book/demo-book-meera-frontend",
        "/css/styles.css",
        "/js/api.js",
    ]:
        res = client.get(path)
        assert res.status_code == 200, f"Failed to serve {path}: {res.status_code}"
