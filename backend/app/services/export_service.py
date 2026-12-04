"""Excel (.xlsx) export service for interviews and structured feedback using OpenPyXL."""

from io import BytesIO
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Feedback, Interview, InterviewParticipant, InterviewStatus, Interviewer, Recruiter
from app.services.dashboard_service import get_dashboard_overview
from app.utils.timezone import format_ist_human


def _style_header(ws, row_idx: int = 1) -> None:
    fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=11)
    for cell in ws[row_idx]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = f"A{row_idx + 1}"


def _autosize_columns(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = str(cell.value or "")
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)


def generate_interviews_excel(
    db: Session,
    recruiter_id: Optional[int] = None,
    job_role_id: Optional[int] = None,
    status_filter: Optional[InterviewStatus] = None,
) -> bytes:
    """Build a multi-sheet .xlsx export containing Interviews, Feedback, and Summary Metrics."""
    overview = get_dashboard_overview(
        db,
        recruiter_id=recruiter_id,
        job_role_id=job_role_id,
        status_filter=status_filter,
    )

    wb = Workbook()

    # Sheet 1: Interviews
    ws_int = wb.active
    ws_int.title = "Interviews"
    ws_int.append(
        [
            "Interview ID",
            "Title",
            "Candidate Name",
            "Candidate Email",
            "Job Role",
            "Recruiter",
            "Primary Interviewer",
            "Panel Interviewers",
            "Interview Type",
            "Status",
            "Start (IST)",
            "End (IST)",
            "Duration (min)",
            "Feedback Progress",
            "Reschedules",
            "Meeting Link",
        ]
    )
    _style_header(ws_int)

    for iv in overview.interviews:
        panel_names = ", ".join(p.full_name for p in iv.participants) or iv.primary_interviewer_name
        ws_int.append(
            [
                iv.id,
                iv.title,
                iv.candidate_name,
                iv.candidate_email,
                iv.job_role_title,
                iv.recruiter_name,
                iv.primary_interviewer_name,
                panel_names,
                iv.interview_type.value,
                iv.status.value,
                format_ist_human(iv.scheduled_start_utc) or iv.scheduled_start_ist,
                format_ist_human(iv.scheduled_end_utc) or iv.scheduled_end_ist,
                iv.duration_minutes,
                f"{iv.feedback_count}/{iv.expected_feedback_count}",
                len(iv.rescheduling_history),
                iv.meeting_link,
            ]
        )
    _autosize_columns(ws_int)

    # Sheet 2: Structured Feedback
    ws_fb = wb.create_sheet(title="Structured Feedback")
    ws_fb.append(
        [
            "Feedback ID",
            "Interview ID",
            "Candidate Name",
            "Job Role",
            "Interviewer",
            "Technical (1-5)",
            "Communication (1-5)",
            "Problem Solving (1-5)",
            "Team/Cultural Fit (1-5)",
            "Overall Score",
            "Recommendation",
            "Comments",
            "Submitted At (IST)",
        ]
    )
    _style_header(ws_fb)

    interview_ids = [iv.id for iv in overview.interviews]
    if interview_ids:
        feedbacks = (
            db.execute(
                select(Feedback)
                .options(
                    joinedload(Feedback.interview).joinedload(Interview.candidate),
                    joinedload(Feedback.interview).joinedload(Interview.job_role),
                    joinedload(Feedback.interviewer).joinedload(Interviewer.user),
                )
                .where(Feedback.interview_id.in_(interview_ids))
                .order_by(Feedback.interview_id, Feedback.submitted_at_utc)
            )
            .unique()
            .scalars()
            .all()
        )
        for fb in feedbacks:
            ws_fb.append(
                [
                    fb.id,
                    fb.interview_id,
                    fb.interview.candidate.full_name if fb.interview and fb.interview.candidate else "",
                    fb.interview.job_role.title if fb.interview and fb.interview.job_role else "",
                    fb.interviewer.user.full_name if fb.interviewer and fb.interviewer.user else "",
                    fb.technical_knowledge,
                    fb.communication_skills,
                    fb.problem_solving_ability,
                    fb.team_cultural_fit,
                    fb.overall_score,
                    fb.recommendation.value.upper(),
                    fb.comments,
                    format_ist_human(fb.submitted_at_utc) or "",
                ]
            )
    _autosize_columns(ws_fb)

    # Sheet 3: Summary Metrics
    ws_sum = wb.create_sheet(title="Summary Metrics")
    ws_sum.append(["Metric", "Value"])
    _style_header(ws_sum)
    m = overview.metrics
    metric_rows = [
        ("Total Active Candidates", m.total_candidates),
        ("Total Interviews", m.total_interviews),
        ("Scheduled Interviews", m.scheduled_interviews),
        ("Upcoming Interviews", m.upcoming_interviews),
        ("Completed Interviews", m.completed_interviews),
        ("Completed Missing Feedback", m.feedback_pending_count),
        ("Rescheduled Interviews", m.rescheduled_interviews),
        ("Cancelled Interviews", m.cancelled_interviews),
    ]
    for label, val in metric_rows:
        ws_sum.append([label, val])
    _autosize_columns(ws_sum)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()
