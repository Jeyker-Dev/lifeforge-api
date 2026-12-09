from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply

MAX_ACTION_TITLE_LENGTH = 200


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

    async def get_active(self, action_id: UUID, user_id: UUID) -> GoalAction | None: ...

    async def get_goal_id_for_user(self, action_id: UUID, user_id: UUID) -> UUID | None: ...

    async def list_for_goal(self, goal_id: UUID, user_id: UUID) -> list[GoalAction]: ...

    async def save(self, action: GoalAction) -> GoalAction: ...

    async def save_many(self, actions: list[GoalAction]) -> list[GoalAction]: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[GoalAction]: ...


class GoalLookup(Protocol):
    """Port to verify whether a goal belongs to a user."""

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...

    async def active_exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...
