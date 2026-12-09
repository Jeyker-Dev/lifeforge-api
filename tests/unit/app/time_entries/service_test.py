from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.time_entries.domain import TimeEntry, TimeEntryWriteData
from app.time_entries.errors import (
    InvalidTimeEntryData,
    TimeEntryBlockNotFound,
    TimeEntryGoalNotFound,
    TimeEntryImmutable,
    TimeEntryNotFound,
)
from app.time_entries.service import TimeEntryService

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeTimeEntryRepository:
    def __init__(self) -> None:
        self.entries: dict[UUID, TimeEntry] = {}

    async def get(self, entry_id: UUID) -> TimeEntry | None:
        return self.entries.get(entry_id)

    async def save(self, entry: TimeEntry) -> TimeEntry:
        self.entries[entry.id] = entry
        return entry

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeEntry]:
        items = [
            e
            for e in self.entries.values()
            if e.user_id == user_id and (since is None or e.server_updated_at > since)
        ]
        return sorted(items, key=lambda e: (e.server_updated_at, e.id))


class FakeGoalLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id


class FakeBlockLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}

    async def exists_for_user(self, user_id: UUID, block_id: UUID) -> bool:
        return self.owned.get(block_id) == user_id


def _data(**overrides: Any) -> TimeEntryWriteData:
    base = TimeEntryWriteData(
        started_at=T0,
        ended_at=T0 + timedelta(minutes=30),
        goal_id=None,
        block_id=None,
        updated_at=T0,
        deleted_at=None,
    )
    return replace(base, **overrides)


async def test_upsert_enforces_range_references_immutability_and_idempotency() -> None:
    alice = uuid4()
    bob = uuid4()
    goal_id = uuid4()
    block_id = uuid4()
    clock = FakeClock(T0)
    service = TimeEntryService(
        entries=FakeTimeEntryRepository(),
        goals=FakeGoalLookup({goal_id: alice}),
        blocks=FakeBlockLookup({block_id: alice}),
        clock=clock,
    )

    with pytest.raises(InvalidTimeEntryData):
        await service.upsert(alice, uuid4(), _data(started_at=T0, ended_at=T0))

    with pytest.raises(TimeEntryGoalNotFound):
        await service.upsert(alice, uuid4(), _data(goal_id=uuid4()))

    with pytest.raises(TimeEntryBlockNotFound):
        await service.upsert(alice, uuid4(), _data(block_id=uuid4()))

    entry_id = uuid4()
    created = await service.upsert(alice, entry_id, _data(goal_id=goal_id, block_id=block_id))
    assert created.server_updated_at == T0

    # Foreign user gets NotFound.
    with pytest.raises(TimeEntryNotFound):
        await service.upsert(bob, entry_id, _data())

    # Idempotent re-send does not advance server_updated_at.
    clock.current = T0 + timedelta(minutes=5)
    resent = await service.upsert(alice, entry_id, _data(goal_id=goal_id, block_id=block_id))
    assert resent == created

    # Mutating ended_at is rejected.
    with pytest.raises(TimeEntryImmutable):
        await service.upsert(
            alice,
            entry_id,
            _data(ended_at=T0 + timedelta(minutes=45), goal_id=goal_id, block_id=block_id),
        )

    # Soft delete is accepted.
    deleted_at = T0 + timedelta(minutes=10)
    deleted = await service.upsert(
        alice,
        entry_id,
        _data(goal_id=goal_id, block_id=block_id, updated_at=deleted_at, deleted_at=deleted_at),
    )
    assert deleted.deleted_at == deleted_at
    assert deleted.server_updated_at == clock.current

    # Un-deleting is rejected.
    with pytest.raises(TimeEntryImmutable):
        await service.upsert(
            alice,
            entry_id,
            _data(goal_id=goal_id, block_id=block_id, deleted_at=None),
        )
