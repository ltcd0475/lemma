"""Learner profile management and Graph-FSRS spaced repetition routes."""

import uuid
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from api.demo_guard import is_demo_active
from api.dependencies import get_learning_app
from application.exceptions import ValidationError
from application.facade import LearningApplication

router = APIRouter(prefix="/api", tags=["users", "fsrs"])


class UpsertUserPayload(BaseModel):
    user_id: Optional[str] = Field(default=None, description="Optional user identifier (auto-generated if omitted)")
    display_name: str = Field(..., description="Visible display name of the learner profile")
    goal: Optional[str] = Field(default="", description="Optional learning goal for personalization")
    preferred_language: Optional[str] = Field(default=None, description="Optional preferred language ('vi' | 'en')")


class SetUserLanguagePayload(BaseModel):
    language: str = Field(..., description="Preferred UI & tutor language ('vi' | 'en')")


class FsrsReviewPayload(BaseModel):
    user_id: str = Field(default="guest_01", description="Learner profile ID")
    concept_id: str = Field(..., description="Concept identifier to review")
    rating: int = Field(..., ge=1, le=4, description="FSRS rating: 1=Again, 2=Hard, 3=Good, 4=Easy")
    target_file: Optional[str] = Field(default="", description="Optional document scope for remaining due count")
    course_id: Optional[str] = Field(default="", description="Optional course workspace ID for remaining due count")


@router.get("/users")
def list_users(
    request: Request,
    user_id: str = "",
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """List all learner profiles with cognitive summaries and FSRS due badge counts."""
    try:
        users = facade.list_users()
        if is_demo_active(request.headers):
            clean_uid = user_id.strip()
            users = [
                u for u in users
                if not (
                    str(u.get("user_id") or "").startswith("demo_")
                    and str(u.get("user_id") or "") != clean_uid
                )
            ]
        return {"users": users}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to list profiles: {str(exc)}")


@router.post("/users")
def create_or_update_user(
    payload: UpsertUserPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Create or update a fast password-free learner profile."""
    clean_name = (payload.display_name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Display name cannot be empty.")

    uid = (payload.user_id or "").strip() or f"learner_{uuid.uuid4().hex[:8]}"
    try:
        user = facade.upsert_user(
            uid,
            clean_name,
            (payload.goal or "").strip(),
            preferred_language=(payload.preferred_language or "").strip(),
        )
        return {"status": "success", "user": user}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save profile: {str(exc)}")


@router.patch("/users/{user_id}/language")
def update_user_language(
    user_id: str,
    payload: SetUserLanguagePayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Persist preferred language ('vi' | 'en') for one learner profile."""
    try:
        user = facade.set_user_language(user_id, payload.language)
        return {"status": "success", "user": user}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update language preference: {str(exc)}")


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Delete a non-default learner profile and its isolated progress/memory."""
    try:
        deleted = facade.delete_user(user_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Learner profile not found.")
        return {"status": "success", "deleted_user_id": user_id}
    except HTTPException:
        raise
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete profile: {str(exc)}")


@router.post("/users/{user_id}/reset")
def reset_user(
    user_id: str,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Reset learning mastery, FSRS schedules, and chat turns for one profile."""
    try:
        facade.reset_user(user_id)
        return {"status": "success", "user_id": user_id}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to reset profile: {str(exc)}")


@router.get("/fsrs/due")
def get_due_fsrs_cards(
    user_id: str = "guest_01",
    target_file: str = "",
    course_id: str = "",
    limit: int = 30,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Return due FSRS flashcards prioritized by active misconceptions and lowest retrievability."""
    try:
        cards = facade.get_due_reviews(
            user_id=user_id.strip() or "guest_01",
            file_name=target_file.strip(),
            course_id=course_id.strip(),
            limit=max(1, min(int(limit or 30), 200)),
        )
        return {"due_count": len(cards), "cards": cards}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load FSRS due cards: {str(exc)}")


@router.post("/fsrs/review")
def submit_fsrs_review(
    payload: FsrsReviewPayload,
    facade: LearningApplication = Depends(get_learning_app),
) -> Dict[str, Any]:
    """Record one FSRS review rating (1..4) and propagate 0.35x implicit boost to 1-hop prerequisites."""
    try:
        result = facade.submit_fsrs_review(
            user_id=payload.user_id.strip() or "guest_01",
            concept_id=payload.concept_id.strip(),
            rating=payload.rating,
            file_name=(payload.target_file or "").strip(),
            course_id=(payload.course_id or "").strip(),
        )
        return {"status": "success", **result}
    except (ValueError, ValidationError) as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to submit FSRS review: {str(exc)}")
