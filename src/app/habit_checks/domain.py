from dataclasses import dataclass
from datetime import date as calendar_date
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply


@dataclass(frozen=True, slots=True)
class HabitCheck:
    """A daily check-in recording completion of a habit, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    habit_id: UUID
    date: calendar_date
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class HabitCheckEdit:
    """The fields a client sends when it creates, edits or deletes a habit check-in."""

    habit_id: UUID
    date: calendar_date
    updated_at: datetime
    deleted_at: datetime | None


class HabitCheckRepository(Protocol):
    """Persistence port for habit check-ins."""

    async def get(self, check_id: UUID) -> HabitCheck | None: ...

    async def exists_for_habit_and_date(
        self,
        habit_id: UUID,
        check_date: calendar_date,
        *,
        exclude_check_id: UUID,
    ) -> bool: ...

    async def save(self, check: HabitCheck) -> HabitCheck: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[HabitCheck]: ...


class HabitLookup(Protocol):
    """Port to verify whether a habit belongs to a user."""

    async def exists_for_user(self, user_id: UUID, habit_id: UUID) -> bool: ...
