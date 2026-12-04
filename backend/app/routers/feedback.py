"""Structured interview feedback endpoints with backend independent feedback protection."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserRole
from app.schemas.feedback import FeedbackCreate, FeedbackOut, InterviewFeedbackBundleOut
from app.security.dependencies import get_current_user, require_roles
from app.services.feedback_service import get_interview_feedback_bundle, submit_feedback

router = APIRouter(prefix="/api/interviews", tags=["Feedback"])


@router.post(
    "/{interview_id}/feedback",
    response_model=FeedbackOut,
    status_code=status.HTTP_201_CREATED,
)
def post_interview_feedback(
    interview_id: int,
    payload: FeedbackCreate,
    current_user: User = Depends(require_roles(UserRole.INTERVIEWER)),
    db: Session = Depends(get_db),
):
    return submit_feedback(db, interview_id, current_user, payload)


@router.get("/{interview_id}/feedback", response_model=InterviewFeedbackBundleOut)
def get_interview_feedback(
    interview_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_interview_feedback_bundle(db, interview_id, current_user)
