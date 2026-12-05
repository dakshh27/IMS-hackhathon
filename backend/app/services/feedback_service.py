"""Structured feedback service with backend independent feedback protection."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Feedback,
    Interview,
    InterviewParticipant,
    InterviewStatus,
    Interviewer,
    User,
    UserRole,
)
from app.schemas.feedback import FeedbackCreate, FeedbackOut, InterviewFeedbackBundleOut
from app.utils.timezone import format_ist_iso, utc_now


def _is_interviewer_participant(db: Session, interview: Interview, interviewer_id: int) -> bool:
    if interview.primary_interviewer_id == interviewer_id:
        return True
    participant = db.execute(
        select(InterviewParticipant).where(
            InterviewParticipant.interview_id == interview.id,
            InterviewParticipant.interviewer_id == interviewer_id,
        )
    ).scalar_one_or_none()
    return participant is not None


def _serialize_feedback(fb: Feedback) -> FeedbackOut:
    interviewer_name = (
        fb.interviewer.user.full_name
        if fb.interviewer and fb.interviewer.user
        else "Interviewer"
    )
    interviewer_title = fb.interviewer.title if fb.interviewer else "Interviewer"
    return FeedbackOut(
        id=fb.id,
        interview_id=fb.interview_id,
        interviewer_id=fb.interviewer_id,
        interviewer_name=interviewer_name,
        interviewer_title=interviewer_title,
        technical_knowledge=fb.technical_knowledge,
        communication_skills=fb.communication_skills,
        problem_solving_ability=fb.problem_solving_ability,
        team_cultural_fit=fb.team_cultural_fit,
        overall_score=fb.overall_score,
        recommendation=fb.recommendation,
        comments=fb.comments,
        submitted_at_utc=fb.submitted_at_utc,
        submitted_at_ist=format_ist_iso(fb.submitted_at_utc) or "",
    )


def submit_feedback(
    db: Session,
    interview_id: int,
    current_user: User,
    payload: FeedbackCreate,
) -> FeedbackOut:
    """Allow a participating interviewer to submit structured 1-5 feedback."""
    if current_user.role != UserRole.INTERVIEWER or not current_user.interviewer_profile:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only assigned interviewers can submit interview feedback",
        )

    interviewer = current_user.interviewer_profile
    interview = db.get(Interview, interview_id)
    if not interview:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Interview not found")

    if interview.status == InterviewStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit feedback for a cancelled interview",
        )

    if not _is_interviewer_participant(db, interview, interviewer.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not an assigned interviewer for this interview",
        )

    existing = db.execute(
        select(Feedback).where(
            Feedback.interview_id == interview_id,
            Feedback.interviewer_id == interviewer.id,
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already submitted feedback for this interview",
        )

    overall = round(
        (
            payload.technical_knowledge
            + payload.communication_skills
            + payload.problem_solving_ability
            + payload.team_cultural_fit
        )
        / 4.0,
        2,
    )

    fb = Feedback(
        interview_id=interview_id,
        interviewer_id=interviewer.id,
        technical_knowledge=payload.technical_knowledge,
        communication_skills=payload.communication_skills,
        problem_solving_ability=payload.problem_solving_ability,
        team_cultural_fit=payload.team_cultural_fit,
        overall_score=overall,
        recommendation=payload.recommendation,
        comments=payload.comments.strip(),
        submitted_at_utc=utc_now(),
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)

    loaded = db.execute(
        select(Feedback)
        .options(joinedload(Feedback.interviewer).joinedload(Interviewer.user))
        .where(Feedback.id == fb.id)
    ).scalar_one()
    return _serialize_feedback(loaded)


def get_interview_feedback_bundle(
    db: Session,
    interview_id: int,
    current_user: User,
) -> InterviewFeedbackBundleOut:
    """
    Retrieve feedback for an interview, enforcing authorization & Independent Feedback Protection:
    - Candidates can view feedback ONLY for their own interviews (403 for other candidates).
    - Recruiters and Hiring Managers see all submitted feedback.
    - Interviewers must be participants AND must have submitted their own feedback
      before they can view any peer feedback.
    """
    interview = db.execute(
        select(Interview)
        .options(
            joinedload(Interview.candidate),
            joinedload(Interview.participants),
            joinedload(Interview.feedbacks)
            .joinedload(Feedback.interviewer)
            .joinedload(Interviewer.user),
        )
        .where(Interview.id == interview_id)
    ).unique().scalar_one_or_none()

    if not interview:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Interview not found")

    total_participants = max(len(interview.participants), 1)
    all_feedbacks = sorted(interview.feedbacks, key=lambda f: f.submitted_at_utc)
    submitted_count = len(all_feedbacks)

    if current_user.role == UserRole.CANDIDATE:
        if (
            not current_user.candidate_profile
            or interview.candidate_id != current_user.candidate_profile.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Candidates can only view feedback for their own interviews",
            )
        serialized = [_serialize_feedback(f) for f in all_feedbacks]
        avg = (
            round(sum(f.overall_score for f in all_feedbacks) / submitted_count, 2)
            if submitted_count > 0
            else None
        )
        return InterviewFeedbackBundleOut(
            interview_id=interview.id,
            interview_title=interview.title,
            candidate_name=interview.candidate.full_name if interview.candidate else "",
            interview_status=interview.status.value,
            can_view_peer_feedback=True,
            viewer_has_submitted=True,
            locked_reason=None,
            total_participants=total_participants,
            submitted_count=submitted_count,
            feedbacks=serialized,
            aggregate_average=avg,
        )

    if current_user.role == UserRole.INTERVIEWER:
        if not current_user.interviewer_profile or not _is_interviewer_participant(
            db, interview, current_user.interviewer_profile.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not an assigned interviewer for this interview",
            )

        viewer_iv_id = current_user.interviewer_profile.id
        viewer_submitted = any(f.interviewer_id == viewer_iv_id for f in all_feedbacks)

        if not viewer_submitted:
            return InterviewFeedbackBundleOut(
                interview_id=interview.id,
                interview_title=interview.title,
                candidate_name=interview.candidate.full_name if interview.candidate else "",
                interview_status=interview.status.value,
                can_view_peer_feedback=False,
                viewer_has_submitted=False,
                locked_reason=(
                    "Independent feedback protection active: submit your own structured evaluation "
                    "before viewing other interviewers' feedback."
                ),
                total_participants=total_participants,
                submitted_count=submitted_count,
                feedbacks=[],
                aggregate_average=None,
            )

        serialized = [_serialize_feedback(f) for f in all_feedbacks]
        avg = (
            round(sum(f.overall_score for f in all_feedbacks) / submitted_count, 2)
            if submitted_count > 0
            else None
        )
        return InterviewFeedbackBundleOut(
            interview_id=interview.id,
            interview_title=interview.title,
            candidate_name=interview.candidate.full_name if interview.candidate else "",
            interview_status=interview.status.value,
            can_view_peer_feedback=True,
            viewer_has_submitted=True,
            locked_reason=None,
            total_participants=total_participants,
            submitted_count=submitted_count,
            feedbacks=serialized,
            aggregate_average=avg,
        )

    # Recruiter or Hiring Manager
    if current_user.role not in {UserRole.RECRUITER, UserRole.HIRING_MANAGER}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    serialized = [_serialize_feedback(f) for f in all_feedbacks]
    avg = (
        round(sum(f.overall_score for f in all_feedbacks) / submitted_count, 2)
        if submitted_count > 0
        else None
    )
    return InterviewFeedbackBundleOut(
        interview_id=interview.id,
        interview_title=interview.title,
        candidate_name=interview.candidate.full_name if interview.candidate else "",
        interview_status=interview.status.value,
        can_view_peer_feedback=True,
        viewer_has_submitted=True,
        locked_reason=None,
        total_participants=total_participants,
        submitted_count=submitted_count,
        feedbacks=serialized,
        aggregate_average=avg,
    )
