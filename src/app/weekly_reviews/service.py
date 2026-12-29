from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.weekly_reviews.domain import (
    WeeklyReview,
    WeeklyReviewEdit,
    WeeklyReviewRepository,
    should_apply,
)
from app.weekly_reviews.errors import WeeklyReviewAlreadyExists, WeeklyReviewNotFound


@dataclass(frozen=True, slots=True)
class WeeklyReviewChanges:
    """Weekly reviews changed after a cursor and the cursor for the next pull."""

    weekly_reviews: list[WeeklyReview]
    cursor: datetime | None


class WeeklyReviewService:
    """Sync use cases for weekly reviews (ADR-002)."""

    def __init__(self, reviews: WeeklyReviewRepository, clock: Clock) -> None:
        self._reviews = reviews
        self._clock = clock

    async def upsert(self, user_id: UUID, review_id: UUID, edit: WeeklyReviewEdit) -> WeeklyReview:
        """Store the client edit if it is newer; return the winning version."""
        existing = await self._reviews.get(review_id)
        if existing is not None and existing.user_id != user_id:
            raise WeeklyReviewNotFound(f"Weekly review {review_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        if await self._reviews.exists_for_user_and_week(
            user_id=user_id,
            week_start=edit.week_start,
            exclude_review_id=review_id,
        ):
            raise WeeklyReviewAlreadyExists(
                f"Weekly review already exists for the week of {edit.week_start}."
            )
        return await self._reviews.save(
            WeeklyReview(
                id=review_id,
                user_id=user_id,
                week_start=edit.week_start,
                neglected_areas=edit.neglected_areas,
                lesson=edit.lesson,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def changes_since(self, user_id: UUID, since: datetime | None) -> WeeklyReviewChanges:
        """Return weekly reviews stored after `since`, deleted ones included."""
        reviews = await self._reviews.changed_since(user_id, since)
        cursor = reviews[-1].server_updated_at if reviews else since
        return WeeklyReviewChanges(weekly_reviews=reviews, cursor=cursor)
