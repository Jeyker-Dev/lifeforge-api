from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply


class GoalStatus(StrEnum):
    """Lifecycle status of a goal."""

    ACTIVE = "active"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class Goal:
    """A life goal inside an area, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    area_id: UUID
    title: str
    why: str | None
    target_date: date | None
    metric_current: float
    metric_target: float
    metric_unit: str
    weekly_hours_target: float
    status: GoalStatus
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class GoalEdit:
    """The fields a client sends when it creates, edits or deletes a goal."""

    area_id: UUID
    title: str
    why: str | None
    target_date: date | None
    metric_current: float
    metric_target: float
    metric_unit: str
    weekly_hours_target: float
    status: GoalStatus
    updated_at: datetime
    deleted_at: datetime | None


class GoalRepository(Protocol):
    """Persistence port for goals."""

    async def get(self, goal_id: UUID) -> Goal | None: ...

    async def exists_for_user(self, goal_id: UUID, user_id: UUID) -> bool: ...

    async def save(self, goal: Goal) -> Goal: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Goal]: ...


class AreaLookup(Protocol):
    """Port to verify whether an area belongs to a user."""

    async def exists_for_user(self, user_id: UUID, area_id: UUID) -> bool: ...
