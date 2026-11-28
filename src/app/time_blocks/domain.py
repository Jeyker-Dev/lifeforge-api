from dataclasses import dataclass
from datetime import date as calendar_date
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply

MAX_TIME_BLOCK_TITLE_LENGTH = 200


class TimeBlockKind(StrEnum):
    """Kind of planned block in a day."""

    GOAL = "goal"
    PROTECTED = "protected"


class ProtectedBlockKind(StrEnum):
    """Subtype of a protected time block."""

    REST = "rest"
    SLEEP = "sleep"
    BUFFER = "buffer"


@dataclass(frozen=True, slots=True)
class TimeBlockSlot:
    """Calendar date and UTC time interval of a block."""

    date: calendar_date
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True, slots=True)
class TimeBlock:
    """A planned time block for a day, synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    date: calendar_date
    start_at: datetime
    end_at: datetime
    kind: TimeBlockKind
    goal_id: UUID | None
    goal_action_id: UUID | None
    protected_kind: ProtectedBlockKind | None
    title: str
    note: str | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class TimeBlockEdit:
    """The fields a client sends when it creates, edits or deletes a time block."""

    date: calendar_date
    start_at: datetime
    end_at: datetime
    kind: TimeBlockKind
    goal_id: UUID | None
    goal_action_id: UUID | None
    protected_kind: ProtectedBlockKind | None
    title: str
    note: str | None
    updated_at: datetime
    deleted_at: datetime | None


class TimeBlockRepository(Protocol):
    """Persistence port for time blocks."""

    async def get(self, block_id: UUID) -> TimeBlock | None: ...

    async def exists_for_user(self, block_id: UUID, user_id: UUID) -> bool: ...

    async def has_overlap(
        self,
        user_id: UUID,
        slot: TimeBlockSlot,
        *,
        exclude_block_id: UUID,
    ) -> bool: ...

    async def list_future_for_goal(
        self,
        goal_id: UUID,
        user_id: UUID,
        *,
        after: datetime,
    ) -> list[TimeBlock]: ...

    async def save(self, block: TimeBlock) -> TimeBlock: ...

    async def save_many(self, blocks: list[TimeBlock]) -> list[TimeBlock]: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeBlock]: ...


class GoalLookup(Protocol):
    """Port to verify whether a goal belongs to a user and is active."""

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...

    async def active_exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...


class GoalActionLookup(Protocol):
    """Port to resolve the owning goal of a user's goal action."""

    async def get_goal_id_for_user(self, user_id: UUID, action_id: UUID) -> UUID | None: ...
