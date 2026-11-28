from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TimeEntry:
    """An immutable record of actual time spent, synced from the mobile app.

    Entries are append-only (ADR-002 / S4): once created, only `deleted_at`
    may transition from `None` to a timestamp. `server_updated_at` drives pulls.
    """

    id: UUID
    user_id: UUID
    started_at: datetime
    ended_at: datetime
    goal_id: UUID | None
    block_id: UUID | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class TimeEntryWriteData:
    """The fields a client sends when creating or soft-deleting a time entry."""

    started_at: datetime
    ended_at: datetime
    goal_id: UUID | None
    block_id: UUID | None
    updated_at: datetime
    deleted_at: datetime | None


def matches_immutable_fields(existing: TimeEntry, incoming: TimeEntryWriteData) -> bool:
    """Return whether `incoming` leaves all immutable fields of `existing` unchanged."""
    return (
        existing.started_at == incoming.started_at
        and existing.ended_at == incoming.ended_at
        and existing.goal_id == incoming.goal_id
        and existing.block_id == incoming.block_id
    )


class TimeEntryRepository(Protocol):
    """Persistence port for time entries."""

    async def get(self, entry_id: UUID) -> TimeEntry | None: ...

    async def save(self, entry: TimeEntry) -> TimeEntry: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeEntry]: ...


class GoalLookup(Protocol):
    """Port to verify whether a goal belongs to a user."""

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool: ...


class TimeBlockLookup(Protocol):
    """Port to verify whether a time block belongs to a user."""

    async def exists_for_user(self, user_id: UUID, block_id: UUID) -> bool: ...
