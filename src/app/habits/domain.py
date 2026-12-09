from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply

MAX_HABIT_TITLE_LENGTH = 200
MIN_HABIT_FREQUENCY = 1
MAX_HABIT_FREQUENCY = 7
REMINDER_TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class HabitStatus(StrEnum):
    """Lifecycle status of a recurring habit."""

    ACTIVE = "active"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class Habit:
    """A recurring habit linked to a goal, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    goal_id: UUID
    title: str
    frequency_per_week: int
    reminder_time: str | None
    status: HabitStatus
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class HabitEdit:
    """The fields a client sends when it creates, edits or deletes a habit."""

    goal_id: UUID
    title: str
    frequency_per_week: int
    reminder_time: str | None
    status: HabitStatus
    updated_at: datetime
    deleted_at: datetime | None


class HabitRepository(Protocol):
    """Persistence port for habits."""

    async def get(self, habit_id: UUID) -> Habit | None: ...

    async def exists_for_user(self, habit_id: UUID, user_id: UUID) -> bool: ...

    async def save(self, habit: Habit) -> Habit: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Habit]: ...


class GoalLookup(Protocol):
    """Port to verify whether a goal belongs to a user."""

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...
