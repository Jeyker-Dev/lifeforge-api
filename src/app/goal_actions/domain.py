from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply


class GoalActionKind(StrEnum):
    """Kind of action inside a goal's action plan."""

    TASK = "task"
    MILESTONE = "milestone"


@dataclass(frozen=True, slots=True)
class GoalAction:
    """An action or milestone inside a goal, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    goal_id: UUID
    title: str
    kind: GoalActionKind
    done: bool
    position: int
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class GoalActionEdit:
    """The fields a client sends when it creates, edits or deletes a goal action."""

    goal_id: UUID
    title: str
    kind: GoalActionKind
    done: bool
    position: int
    updated_at: datetime
    deleted_at: datetime | None


class GoalActionRepository(Protocol):
    """Persistence port for goal actions."""

    async def get(self, action_id: UUID) -> GoalAction | None: ...

    async def save(self, action: GoalAction) -> GoalAction: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[GoalAction]: ...


class GoalLookup(Protocol):
    """Port to verify whether a goal belongs to a user."""

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...
