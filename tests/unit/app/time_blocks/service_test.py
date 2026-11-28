from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.time_blocks.domain import (
    ProtectedBlockKind,
    TimeBlock,
    TimeBlockEdit,
    TimeBlockKind,
    TimeBlockSlot,
)
from app.time_blocks.errors import (
    InvalidTimeBlockData,
    TimeBlockGoalActionMismatch,
    TimeBlockGoalActionNotFound,
    TimeBlockGoalNotFound,
    TimeBlockNotFound,
    TimeBlockOverlap,
)
from app.time_blocks.service import TimeBlockService

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
BLOCK_DATE = date(2026, 11, 28)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeTimeBlockRepository:
    def __init__(self) -> None:
        self.blocks: dict[UUID, TimeBlock] = {}

    async def get(self, block_id: UUID) -> TimeBlock | None:
        return self.blocks.get(block_id)

    async def exists_for_user(self, block_id: UUID, user_id: UUID) -> bool:
        block = self.blocks.get(block_id)
        return block is not None and block.user_id == user_id

    async def has_overlap(
        self,
        user_id: UUID,
        slot: TimeBlockSlot,
        *,
        exclude_block_id: UUID,
    ) -> bool:
        return any(
            b.user_id == user_id
            and b.date == slot.date
            and b.deleted_at is None
            and b.id != exclude_block_id
            and b.start_at < slot.end_at
            and b.end_at > slot.start_at
            for b in self.blocks.values()
        )

    async def list_future_for_goal(
        self,
        goal_id: UUID,
        user_id: UUID,
        *,
        after: datetime,
    ) -> list[TimeBlock]:
        items = [
            b
            for b in self.blocks.values()
            if b.user_id == user_id
            and b.goal_id == goal_id
            and b.deleted_at is None
            and b.start_at > after
        ]
        return sorted(items, key=lambda b: (b.start_at, b.id))

    async def save(self, block: TimeBlock) -> TimeBlock:
        self.blocks[block.id] = block
        return block

    async def save_many(self, blocks: list[TimeBlock]) -> list[TimeBlock]:
        for block in blocks:
            self.blocks[block.id] = block
        return blocks

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeBlock]:
        items = [
            b
            for b in self.blocks.values()
            if b.user_id == user_id and (since is None or b.server_updated_at > since)
        ]
        return sorted(items, key=lambda b: (b.server_updated_at, b.id))


class FakeGoalLookup:
    def __init__(
        self,
        owned: dict[UUID, UUID] | None = None,
        deleted: set[UUID] | None = None,
    ) -> None:
        self.owned = owned or {}
        self.deleted = deleted or set()

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id

    async def active_exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id and goal_id not in self.deleted


class FakeGoalActionLookup:
    def __init__(self, actions: dict[UUID, tuple[UUID, UUID]] | None = None) -> None:
        # action_id -> (user_id, goal_id)
        self.actions = actions or {}

    async def get_goal_id_for_user(self, user_id: UUID, action_id: UUID) -> UUID | None:
        entry = self.actions.get(action_id)
        if entry is None or entry[0] != user_id:
            return None
        return entry[1]


def _goal_edit(goal_id: UUID | None, **overrides: Any) -> TimeBlockEdit:
    base = TimeBlockEdit(
        date=BLOCK_DATE,
        start_at=T0,
        end_at=T0 + timedelta(hours=1),
        kind=TimeBlockKind.GOAL,
        goal_id=goal_id,
        goal_action_id=None,
        protected_kind=None,
        title="Deep work",
        note=None,
        updated_at=T0,
        deleted_at=None,
    )
    return replace(base, **overrides)


def _protected_edit(**overrides: Any) -> TimeBlockEdit:
    base = TimeBlockEdit(
        date=BLOCK_DATE,
        start_at=T0,
        end_at=T0 + timedelta(hours=1),
        kind=TimeBlockKind.PROTECTED,
        goal_id=None,
        goal_action_id=None,
        protected_kind=ProtectedBlockKind.REST,
        title="Rest",
        note=None,
        updated_at=T0,
        deleted_at=None,
    )
    return replace(base, **overrides)


async def test_upsert_validates_domain_invariants() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    service = TimeBlockService(
        blocks=FakeTimeBlockRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        actions=FakeGoalActionLookup(),
        clock=FakeClock(T0),
    )

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(user_id, uuid4(), _goal_edit(goal_id, end_at=T0))

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(user_id, uuid4(), _goal_edit(None))

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(
            user_id, uuid4(), _goal_edit(goal_id, protected_kind=ProtectedBlockKind.REST)
        )

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(user_id, uuid4(), _protected_edit(protected_kind=None))

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(user_id, uuid4(), _protected_edit(goal_id=goal_id))

    with pytest.raises(InvalidTimeBlockData):
        await service.upsert(user_id, uuid4(), _protected_edit(title="   "))


async def test_upsert_validates_goal_and_action_ownership_and_overlap() -> None:
    alice = uuid4()
    bob = uuid4()
    goal_a = uuid4()
    goal_b = uuid4()
    deleted_goal = uuid4()
    action_on_b = uuid4()

    service = TimeBlockService(
        blocks=FakeTimeBlockRepository(),
        goals=FakeGoalLookup(
            owned={goal_a: alice, goal_b: alice, deleted_goal: alice},
            deleted={deleted_goal},
        ),
        actions=FakeGoalActionLookup({action_on_b: (alice, goal_b)}),
        clock=FakeClock(T0),
    )

    with pytest.raises(TimeBlockGoalNotFound):
        await service.upsert(alice, uuid4(), _goal_edit(deleted_goal))

    with pytest.raises(TimeBlockGoalActionNotFound):
        await service.upsert(alice, uuid4(), _goal_edit(goal_a, goal_action_id=uuid4()))

    with pytest.raises(TimeBlockGoalActionMismatch):
        await service.upsert(alice, uuid4(), _goal_edit(goal_a, goal_action_id=action_on_b))

    block_id = uuid4()
    saved = await service.upsert(alice, block_id, _goal_edit(goal_b, goal_action_id=action_on_b))
    assert saved.id == block_id

    with pytest.raises(TimeBlockNotFound):
        await service.upsert(bob, block_id, _protected_edit(updated_at=T0 + timedelta(minutes=1)))

    with pytest.raises(TimeBlockOverlap):
        await service.upsert(
            alice,
            uuid4(),
            _protected_edit(start_at=T0 + timedelta(minutes=30), end_at=T0 + timedelta(hours=2)),
        )


async def test_soft_delete_future_for_goal_only_deletes_active_future_blocks() -> None:
    alice = uuid4()
    goal_id = uuid4()
    other_goal_id = uuid4()
    repo = FakeTimeBlockRepository()
    service = TimeBlockService(
        blocks=repo,
        goals=FakeGoalLookup({goal_id: alice, other_goal_id: alice}),
        actions=FakeGoalActionLookup(),
        clock=FakeClock(T0),
    )

    delete_at = T0 + timedelta(hours=2)
    past_id = uuid4()
    boundary_id = uuid4()
    future_id = uuid4()
    other_goal_future_id = uuid4()

    await service.upsert(
        alice, past_id, _goal_edit(goal_id, start_at=T0, end_at=T0 + timedelta(hours=1))
    )
    await service.upsert(
        alice,
        boundary_id,
        _goal_edit(goal_id, start_at=delete_at, end_at=delete_at + timedelta(hours=1)),
    )
    await service.upsert(
        alice,
        future_id,
        _goal_edit(
            goal_id,
            start_at=delete_at + timedelta(hours=1),
            end_at=delete_at + timedelta(hours=2),
        ),
    )
    await service.upsert(
        alice,
        other_goal_future_id,
        _goal_edit(
            other_goal_id,
            start_at=delete_at + timedelta(hours=3),
            end_at=delete_at + timedelta(hours=4),
        ),
    )

    deleted = await service.soft_delete_future_for_goal(alice, goal_id, delete_at)

    assert [b.id for b in deleted] == [future_id]
    assert deleted[0].deleted_at == delete_at
    assert deleted[0].updated_at == delete_at
    assert deleted[0].server_updated_at == delete_at
    assert repo.blocks[past_id].deleted_at is None
    assert repo.blocks[boundary_id].deleted_at is None
    assert repo.blocks[other_goal_future_id].deleted_at is None
