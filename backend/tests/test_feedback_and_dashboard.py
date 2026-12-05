"""Tests for structured feedback, independent feedback protection, dashboard stats, and Excel export."""

from io import BytesIO

from openpyxl import load_workbook

from tests.conftest import login_as


def test_independent_feedback_protection_and_submission(client):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    hm_headers = login_as(client, "vikram.kapoor@interviewflow.dev", "Manager123!")
    arjun_headers = login_as(client, "arjun.nair@interviewflow.dev", "Interviewer123!")
    devansh_headers = login_as(client, "devansh.joshi@interviewflow.dev", "Interviewer123!")
    kabir_headers = login_as(client, "kabir.verma@interviewflow.dev", "Interviewer123!")
    cand_headers = login_as(client, "aarav.patel@candidates.interviewflow.dev", "Candidate123!")

    # Locate Siddharth Rao's panel interview (Arjun submitted, Devansh has NOT)
    interviews = client.get("/api/interviews", headers=rec_headers).json()
    panel_iv = next(i for i in interviews if i["candidate_name"] == "Siddharth Rao")
    iv_id = panel_iv["id"]

    # 1. Devansh has NOT submitted -> backend MUST block peer feedback!
    locked_res = client.get(f"/api/interviews/{iv_id}/feedback", headers=devansh_headers)
    assert locked_res.status_code == 200
    locked_data = locked_res.json()
    assert locked_data["can_view_peer_feedback"] is False
    assert locked_data["viewer_has_submitted"] is False
    assert locked_data["feedbacks"] == []
    assert locked_data["aggregate_average"] is None
    assert locked_data["submitted_count"] == 1
    assert locked_data["total_participants"] == 2

    # 2. Arjun ALREADY submitted -> Arjun CAN view
    arjun_view = client.get(f"/api/interviews/{iv_id}/feedback", headers=arjun_headers)
    assert arjun_view.status_code == 200
    assert arjun_view.json()["can_view_peer_feedback"] is True
    assert len(arjun_view.json()["feedbacks"]) == 1

    # 3. Non-participant interviewer & unrelated candidate are blocked with 403
    assert client.get(f"/api/interviews/{iv_id}/feedback", headers=kabir_headers).status_code == 403
    assert client.get(f"/api/interviews/{iv_id}/feedback", headers=cand_headers).status_code == 403

    # 3b. The interview's OWN candidate (Siddharth Rao) CAN view their own feedback
    siddharth_headers = login_as(client, "siddharth.rao@candidates.interviewflow.dev", "Candidate123!")
    own_fb = client.get(f"/api/interviews/{iv_id}/feedback", headers=siddharth_headers)
    assert own_fb.status_code == 200
    assert len(own_fb.json()["feedbacks"]) == 1

    # 4. Recruiter and Hiring Manager can view anytime
    assert len(client.get(f"/api/interviews/{iv_id}/feedback", headers=rec_headers).json()["feedbacks"]) == 1
    assert len(client.get(f"/api/interviews/{iv_id}/feedback", headers=hm_headers).json()["feedbacks"]) == 1

    # 5. Invalid rating (>5) rejected
    bad_fb = client.post(
        f"/api/interviews/{iv_id}/feedback",
        headers=devansh_headers,
        json={
            "technical_knowledge": 6,
            "communication_skills": 4,
            "problem_solving_ability": 5,
            "team_cultural_fit": 4,
            "recommendation": "advance",
            "comments": "Invalid score test",
        },
    )
    assert bad_fb.status_code == 422

    # 6. Devansh submits valid independent feedback
    submit_res = client.post(
        f"/api/interviews/{iv_id}/feedback",
        headers=devansh_headers,
        json={
            "technical_knowledge": 4,
            "communication_skills": 5,
            "problem_solving_ability": 4,
            "team_cultural_fit": 5,
            "recommendation": "advance",
            "comments": "Strong architectural communication and collaboration.",
        },
    )
    assert submit_res.status_code == 201, submit_res.text
    assert submit_res.json()["overall_score"] == 4.5

    # 7. Duplicate submission by Devansh rejected (409)
    dup_res = client.post(
        f"/api/interviews/{iv_id}/feedback",
        headers=devansh_headers,
        json={
            "technical_knowledge": 4,
            "communication_skills": 5,
            "problem_solving_ability": 4,
            "team_cultural_fit": 5,
            "recommendation": "advance",
            "comments": "Duplicate attempt",
        },
    )
    assert dup_res.status_code == 409

    # 8. Now Devansh CAN see both evaluations!
    unlocked_res = client.get(f"/api/interviews/{iv_id}/feedback", headers=devansh_headers)
    assert unlocked_res.status_code == 200
    unlocked = unlocked_res.json()
    assert unlocked["can_view_peer_feedback"] is True
    assert unlocked["viewer_has_submitted"] is True
    assert len(unlocked["feedbacks"]) == 2
    assert unlocked["aggregate_average"] == 4.5


def test_dashboard_stats_filters_and_excel_export(client):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    hm_headers = login_as(client, "vikram.kapoor@interviewflow.dev", "Manager123!")

    overview_res = client.get("/api/dashboard/overview", headers=rec_headers)
    assert overview_res.status_code == 200
    ov = overview_res.json()
    m = ov["metrics"]
    assert m["total_candidates"] >= 10
    assert m["total_interviews"] >= 6
    assert m["completed_interviews"] >= 3
    assert m["feedback_pending_count"] >= 2  # Siddharth (partial) & Neha (missing)
    assert m["rescheduled_interviews"] >= 1
    assert m["cancelled_interviews"] >= 1

    # Status board includes highlighted feedback_pending items
    board = ov["status_board"]
    assert len(board["feedback_pending"]) >= 2
    assert all(item["feedback_pending"] is True for item in board["feedback_pending"])

    # Filter by status=completed
    filtered = client.get("/api/dashboard/overview?status=completed", headers=rec_headers).json()
    assert all(i["status"] == "completed" for i in filtered["interviews"])

    # Workload and comparison endpoints
    workload = client.get("/api/dashboard/workload", headers=hm_headers)
    assert workload.status_code == 200
    assert len(workload.json()) == 5

    comp = client.get("/api/dashboard/candidate-comparison", headers=hm_headers)
    assert comp.status_code == 200
    assert len(comp.json()) >= 10

    # Excel export (.xlsx)
    xlsx_res = client.get("/api/dashboard/export.xlsx", headers=rec_headers)
    assert xlsx_res.status_code == 200
    assert "spreadsheetml" in xlsx_res.headers["content-type"]

    wb = load_workbook(BytesIO(xlsx_res.content))
    assert "Interviews" in wb.sheetnames
    assert "Structured Feedback" in wb.sheetnames
    assert "Summary Metrics" in wb.sheetnames
    assert wb["Interviews"].max_row >= 7
    assert wb["Structured Feedback"].max_row >= 3
