from dataclasses import dataclass
from datetime import date as calendar_date
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply

NEGLECT_REASONS = ("no_time", "forgot", "unrealistic_plan", "other")
MAX_LESSON_LENGTH = 2000


@dataclass(frozen=True, slots=True)
class NeglectedArea:
    """Why a neglected area fell short during the reviewed week."""

    area_id: UUID
    reason: str


@dataclass(frozen=True, slots=True)
class WeeklyReview:
    """One user's review of one week, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    week_start: calendar_date
    neglected_areas: tuple[NeglectedArea, ...]
    lesson: str | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class WeeklyReviewEdit:
    """The fields a client sends when it creates, edits or deletes a weekly review."""

    week_start: calendar_date
    neglected_areas: tuple[NeglectedArea, ...]
    lesson: str | None
    updated_at: datetime
    deleted_at: datetime | None


class WeeklyReviewRepository(Protocol):
    """Persistence port for weekly reviews."""

    async def get(self, review_id: UUID) -> WeeklyReview | None: ...

    async def exists_for_user_and_week(
        self,
        user_id: UUID,
        week_start: calendar_date,
        *,
        exclude_review_id: UUID,
    ) -> bool: ...

    async def save(self, review: WeeklyReview) -> WeeklyReview: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[WeeklyReview]: ...
