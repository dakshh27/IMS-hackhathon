"""Tests for Authentication, Role-Based Access Control, and Alembic migrations."""

from pathlib import Path
import subprocess
import sys

from tests.conftest import login_as


def test_login_success_and_me(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ananya.sharma@interviewflow.dev", "password": "Recruiter123!"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["access_token"]
    assert data["user"]["role"] == "recruiter"
    assert data["user"]["recruiter_id"] is not None

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ananya.sharma@interviewflow.dev"


def test_login_invalid_credentials(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ananya.sharma@interviewflow.dev", "password": "WrongPassword!"},
    )
    assert res.status_code == 401


def test_unauthenticated_access_blocked(client):
    assert client.get("/api/candidates").status_code == 401
    assert client.get("/api/dashboard/overview").status_code == 401
    assert client.get("/api/availability").status_code == 401
    assert client.get("/api/interviews").status_code == 401


def test_rbac_enforcement_across_all_roles(client):
    rec_headers = login_as(client, "ananya.sharma@interviewflow.dev", "Recruiter123!")
    iv_headers = login_as(client, "arjun.nair@interviewflow.dev", "Interviewer123!")
    cand_headers = login_as(client, "aarav.patel@candidates.interviewflow.dev", "Candidate123!")
    hm_headers = login_as(client, "vikram.kapoor@interviewflow.dev", "Manager123!")

    # Candidate cannot access recruiter/interviewer/HM endpoints
    assert client.get("/api/candidates", headers=cand_headers).status_code == 403
    assert client.get("/api/dashboard/overview", headers=cand_headers).status_code == 403
    assert client.get("/api/availability", headers=cand_headers).status_code == 403
    assert client.get("/api/dashboard/export.xlsx", headers=cand_headers).status_code == 403

    # Interviewer cannot create candidates or access dashboard overview
    assert client.get("/api/dashboard/overview", headers=iv_headers).status_code == 403
    assert (
        client.post(
            "/api/candidates",
            headers=iv_headers,
            json={"full_name": "Test", "email": "t@t.com", "job_role_id": 1},
        ).status_code
        == 403
    )

    # Hiring manager can view dashboard & comparison, but cannot create candidates or submit feedback
    assert client.get("/api/dashboard/overview", headers=hm_headers).status_code == 200
    assert client.get("/api/dashboard/candidate-comparison", headers=hm_headers).status_code == 200
    assert (
        client.post(
            "/api/candidates",
            headers=hm_headers,
            json={"full_name": "Test", "email": "t2@t.com", "job_role_id": 1},
        ).status_code
        == 403
    )

    # Recruiter can access candidates and overview
    assert client.get("/api/candidates", headers=rec_headers).status_code == 200
    assert client.get("/api/dashboard/overview", headers=rec_headers).status_code == 200

    # Candidate can only see their own interviews
    cand_ivs = client.get("/api/interviews", headers=cand_headers)
    assert cand_ivs.status_code == 200
    assert all(iv["candidate_email"] == "aarav.patel@candidates.interviewflow.dev" for iv in cand_ivs.json())

    # Candidate cannot access another candidate's interview
    all_ivs = client.get("/api/interviews", headers=rec_headers).json()
    other_iv = next(iv for iv in all_ivs if iv["candidate_email"] != "aarav.patel@candidates.interviewflow.dev")
    assert client.get(f"/api/interviews/{other_iv['id']}", headers=cand_headers).status_code == 403


def test_alembic_upgrade_head_clean(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_db = tmp_path / "alembic_verify.db"
    env = {
        "PATH": "",
        **dict(__import__("os").environ),
        "DATABASE_URL": f"sqlite:///{alembic_db}",
    }
    alembic_exe = Path(sys.executable).parent / ("alembic.exe" if sys.platform == "win32" else "alembic")
    proc = subprocess.run(
        [str(alembic_exe), "upgrade", "head"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
