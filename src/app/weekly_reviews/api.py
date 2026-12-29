from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.users.domain import User
from app.weekly_reviews.domain import WeeklyReviewEdit
from app.weekly_reviews.errors import WeeklyReviewAlreadyExists, WeeklyReviewNotFound
from app.weekly_reviews.repository import SqlAlchemyWeeklyReviewRepository
from app.weekly_reviews.schemas import (
    WeeklyReviewChangesResponse,
    WeeklyReviewResponse,
    WeeklyReviewWrite,
)
from app.weekly_reviews.service import WeeklyReviewService

router = APIRouter(prefix="/weekly-reviews", tags=["weekly-reviews"])


def get_weekly_review_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WeeklyReviewService:
    clock: Clock = request.app.state.clock
    return WeeklyReviewService(reviews=SqlAlchemyWeeklyReviewRepository(session), clock=clock)


@router.get("", response_model=WeeklyReviewChangesResponse)
async def list_weekly_review_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[WeeklyReviewService, Depends(get_weekly_review_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> WeeklyReviewChangesResponse:
    """Return weekly reviews changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return WeeklyReviewChangesResponse(
        weekly_reviews=[WeeklyReviewResponse.from_domain(r) for r in changes.weekly_reviews],
        cursor=changes.cursor,
    )


@router.put("/{review_id}", response_model=WeeklyReviewResponse)
async def upsert_weekly_review(
    review_id: UUID,
    payload: WeeklyReviewWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[WeeklyReviewService, Depends(get_weekly_review_service)],
) -> WeeklyReviewResponse:
    """Create or update a weekly review; the newest `updated_at` wins."""
    try:
        review = await service.upsert(
            current_user.id,
            review_id,
            WeeklyReviewEdit(
                week_start=payload.week_start,
                neglected_areas=payload.neglected_areas_domain(),
                lesson=payload.lesson,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except WeeklyReviewNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Weekly review not found"
        ) from exc
    except WeeklyReviewAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Weekly review already exists for this week",
        ) from exc
    return WeeklyReviewResponse.from_domain(review)
