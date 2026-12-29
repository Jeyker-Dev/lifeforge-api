from datetime import date as calendar_date
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.weekly_reviews.domain import NeglectedArea, WeeklyReview
from app.weekly_reviews.models import WeeklyReviewModel


def _to_domain(model: WeeklyReviewModel) -> WeeklyReview:
    return WeeklyReview(
        id=model.id,
        user_id=model.user_id,
        week_start=model.week_start,
        neglected_areas=tuple(
            NeglectedArea(area_id=UUID(item["area_id"]), reason=item["reason"])
            for item in model.neglected_areas
        ),
        lesson=model.lesson,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


def _apply_fields(model: WeeklyReviewModel, review: WeeklyReview) -> None:
    model.week_start = review.week_start
    model.neglected_areas = [
        {"area_id": str(item.area_id), "reason": item.reason} for item in review.neglected_areas
    ]
    model.lesson = review.lesson
    model.updated_at = review.updated_at
    model.deleted_at = review.deleted_at
    model.server_updated_at = review.server_updated_at


class SqlAlchemyWeeklyReviewRepository:
    """SQLAlchemy implementation of WeeklyReviewRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, review_id: UUID) -> WeeklyReview | None:
        model = await self._session.get(WeeklyReviewModel, review_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def exists_for_user_and_week(
        self,
        user_id: UUID,
        week_start: calendar_date,
        *,
        exclude_review_id: UUID,
    ) -> bool:
        stmt = select(WeeklyReviewModel.id).where(
            WeeklyReviewModel.user_id == user_id,
            WeeklyReviewModel.week_start == week_start,
            WeeklyReviewModel.id != exclude_review_id,
        )
        result = await self._session.execute(stmt)
        return result.first() is not None

    async def save(self, review: WeeklyReview) -> WeeklyReview:
        model = await self._session.get(WeeklyReviewModel, review.id)
        if model is None:
            model = WeeklyReviewModel(id=review.id, user_id=review.user_id)
            self._session.add(model)
        _apply_fields(model, review)
        await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[WeeklyReview]:
        stmt = select(WeeklyReviewModel).where(WeeklyReviewModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(WeeklyReviewModel.server_updated_at > since)
        stmt = stmt.order_by(WeeklyReviewModel.server_updated_at, WeeklyReviewModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
