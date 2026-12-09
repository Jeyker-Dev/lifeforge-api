from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.time_entries.domain import (
    GoalLookup,
    TimeBlockLookup,
    TimeEntry,
    TimeEntryRepository,
    TimeEntryWriteData,
    matches_immutable_fields,
)
from app.time_entries.errors import (
    InvalidTimeEntryData,
    TimeEntryBlockNotFound,
    TimeEntryGoalNotFound,
    TimeEntryImmutable,
    TimeEntryNotFound,
)


@dataclass(frozen=True, slots=True)
class TimeEntryChanges:
    """Time entries changed after a cursor and the cursor for the next pull."""

    time_entries: list[TimeEntry]
    cursor: datetime | None


class TimeEntryService:
    """Sync use cases for immutable time entries (ADR-002 / S4)."""

    def __init__(
        self,
        entries: TimeEntryRepository,
        goals: GoalLookup,
        blocks: TimeBlockLookup,
        clock: Clock,
    ) -> None:
        self._entries = entries
        self._goals = goals
        self._blocks = blocks
        self._clock = clock

    async def _validate_references(self, user_id: UUID, data: TimeEntryWriteData) -> None:
        if data.goal_id is not None and not await self._goals.exists_for_user(
            user_id=user_id, goal_id=data.goal_id
        ):
            raise TimeEntryGoalNotFound(f"Goal {data.goal_id} not found.")
        if data.block_id is not None and not await self._blocks.exists_for_user(
            user_id=user_id, block_id=data.block_id
        ):
            raise TimeEntryBlockNotFound(f"Time block {data.block_id} not found.")

    async def _handle_existing(
        self, existing: TimeEntry, incoming: TimeEntryWriteData
    ) -> TimeEntry:
        if not matches_immutable_fields(existing, incoming):
            raise TimeEntryImmutable("Time entries are immutable and can only be soft-deleted.")
        if existing.deleted_at is None:
            if incoming.deleted_at is None:
                return existing
            return await self._entries.save(
                replace(
                    existing,
                    updated_at=max(existing.updated_at, incoming.updated_at),
                    deleted_at=incoming.deleted_at,
                    server_updated_at=self._clock.now(),
                )
            )
        if incoming.deleted_at == existing.deleted_at:
            return existing
        raise TimeEntryImmutable("Time entries are immutable and can only be soft-deleted.")

    async def upsert(self, user_id: UUID, entry_id: UUID, data: TimeEntryWriteData) -> TimeEntry:
        """Create a new entry, soft-delete an existing one, or return idempotently."""
        existing = await self._entries.get(entry_id)
        if existing is not None and existing.user_id != user_id:
            raise TimeEntryNotFound(f"Time entry {entry_id} not found.")
        if data.ended_at <= data.started_at:
            raise InvalidTimeEntryData("ended_at must be after started_at.")
        if existing is not None:
            return await self._handle_existing(existing, data)
        await self._validate_references(user_id, data)
        return await self._entries.save(
            TimeEntry(
                id=entry_id,
                user_id=user_id,
                started_at=data.started_at,
                ended_at=data.ended_at,
                goal_id=data.goal_id,
                block_id=data.block_id,
                updated_at=data.updated_at,
                deleted_at=data.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def changes_since(self, user_id: UUID, since: datetime | None) -> TimeEntryChanges:
        """Return time entries stored after `since`, deleted ones included."""
        entries = await self._entries.changed_since(user_id, since)
        cursor = entries[-1].server_updated_at if entries else since
        return TimeEntryChanges(time_entries=entries, cursor=cursor)
