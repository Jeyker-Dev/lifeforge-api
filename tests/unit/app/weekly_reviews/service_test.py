from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.weekly_reviews.domain import NeglectedArea, WeeklyReview, WeeklyReviewEdit
from app.weekly_reviews.errors import WeeklyReviewAlreadyExists, WeeklyReviewNotFound
from app.weekly_reviews.service import WeeklyReviewService

T0 = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)
WEEK = date(2026, 12, 21)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeWeeklyReviewRepository:
    def __init__(self) -> None:
        self.reviews: dict[UUID, WeeklyReview] = {}

    async def get(self, review_id: UUID) -> WeeklyReview | None:
        return self.reviews.get(review_id)

    async def exists_for_user_and_week(
        self, user_id: UUID, week_start: date, *, exclude_review_id: UUID
    ) -> bool:
        return any(
            r.user_id == user_id and r.week_start == week_start and r.id != exclude_review_id
            for r in self.reviews.values()
        )

    async def save(self, review: WeeklyReview) -> WeeklyReview:
        self.reviews[review.id] = review
        return review

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[WeeklyReview]:
        items = [
            r
            for r in self.reviews.values()
            if r.user_id == user_id and (since is None or r.server_updated_at > since)
        ]
        return sorted(items, key=lambda r: (r.server_updated_at, r.id))


def _edit(
    *,
    week: date = WEEK,
    lesson: str | None = "Agendar llamadas antes de cenar",
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
) -> WeeklyReviewEdit:
    return WeeklyReviewEdit(
        week_start=week,
        neglected_areas=(NeglectedArea(area_id=uuid4(), reason="no_time"),),
        lesson=lesson,
        updated_at=updated_at,
        deleted_at=deleted_at,
    )


def _service() -> tuple[WeeklyReviewService, FakeWeeklyReviewRepository, FakeClock]:
    repo = FakeWeeklyReviewRepository()
    clock = FakeClock(T0)
    return WeeklyReviewService(reviews=repo, clock=clock), repo, clock


async def test_upsert_creates_review_stamped_with_server_time() -> None:
    service, _, clock = _service()
    clock.current = T0 + timedelta(minutes=3)
    user_id, review_id = uuid4(), uuid4()

    review = await service.upsert(user_id, review_id, _edit())

    assert review.id == review_id
    assert review.user_id == user_id
    assert review.updated_at == T0
    assert review.server_updated_at == clock.current


async def test_upsert_ignores_older_and_equal_edits() -> None:
    service, _, _ = _service()
    user_id, review_id = uuid4(), uuid4()
    stored = await service.upsert(user_id, review_id, _edit(lesson="first"))

    same = await service.upsert(user_id, review_id, _edit(lesson="same time"))
    older = await service.upsert(
        user_id, review_id, _edit(lesson="older", updated_at=T0 - timedelta(minutes=1))
    )

    assert same == stored
    assert older == stored


async def test_upsert_rejects_review_owned_by_another_user() -> None:
    service, _, _ = _service()
    review_id = uuid4()
    await service.upsert(uuid4(), review_id, _edit())

    with pytest.raises(WeeklyReviewNotFound):
        await service.upsert(uuid4(), review_id, _edit(updated_at=T0 + timedelta(hours=1)))


async def test_upsert_rejects_second_review_for_the_same_week() -> None:
    service, _, _ = _service()
    user_id = uuid4()
    await service.upsert(user_id, uuid4(), _edit())

    with pytest.raises(WeeklyReviewAlreadyExists):
        await service.upsert(user_id, uuid4(), _edit())


async def test_same_week_is_allowed_for_different_users() -> None:
    service, _, _ = _service()
    await service.upsert(uuid4(), uuid4(), _edit())

    review = await service.upsert(uuid4(), uuid4(), _edit())

    assert review.week_start == WEEK


async def test_changes_since_returns_only_own_changes_with_deleted_and_cursor() -> None:
    service, _, clock = _service()
    user_id, other_id = uuid4(), uuid4()
    await service.upsert(other_id, uuid4(), _edit())
    kept, gone = uuid4(), uuid4()
    await service.upsert(user_id, kept, _edit(week=date(2026, 12, 14)))
    clock.current = T0 + timedelta(minutes=1)
    await service.upsert(user_id, gone, _edit(deleted_at=T0 + timedelta(seconds=30), updated_at=T0))

    everything = await service.changes_since(user_id, None)
    after_first = await service.changes_since(user_id, T0)
    empty = await service.changes_since(user_id, clock.current)

    assert [r.id for r in everything.weekly_reviews] == [kept, gone]
    assert everything.weekly_reviews[1].deleted_at is not None
    assert everything.cursor == clock.current
    assert [r.id for r in after_first.weekly_reviews] == [gone]
    assert empty.weekly_reviews == []
    assert empty.cursor == clock.current
