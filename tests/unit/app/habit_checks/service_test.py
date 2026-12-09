from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.habit_checks.domain import HabitCheck, HabitCheckEdit
from app.habit_checks.errors import (
    HabitCheckAlreadyExists,
    HabitCheckHabitNotFound,
    HabitCheckNotFound,
)
from app.habit_checks.service import HabitCheckService

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
CHECK_DATE = date(2026, 12, 9)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeHabitCheckRepository:
    def __init__(self) -> None:
        self.checks: dict[UUID, HabitCheck] = {}

    async def get(self, check_id: UUID) -> HabitCheck | None:
        return self.checks.get(check_id)

    async def exists_for_habit_and_date(
        self,
        habit_id: UUID,
        check_date: date,
        *,
        exclude_check_id: UUID,
    ) -> bool:
        return any(
            c.habit_id == habit_id and c.date == check_date and c.id != exclude_check_id
            for c in self.checks.values()
        )

    async def save(self, check: HabitCheck) -> HabitCheck:
        self.checks[check.id] = check
        return check

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[HabitCheck]:
        items = [
            check
            for check in self.checks.values()
            if check.user_id == user_id and (since is None or check.server_updated_at > since)
        ]
        return sorted(items, key=lambda c: (c.server_updated_at, c.id))


class FakeHabitLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}

    async def exists_for_user(self, user_id: UUID, habit_id: UUID) -> bool:
        return self.owned.get(habit_id) == user_id


def _edit(
    habit_id: UUID,
    *,
    check_date: date = CHECK_DATE,
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
) -> HabitCheckEdit:
    return HabitCheckEdit(
        habit_id=habit_id,
        date=check_date,
        updated_at=updated_at,
        deleted_at=deleted_at,
    )


async def test_upsert_creates_check_when_habit_belongs_to_user() -> None:
    user_id = uuid4()
    habit_id = uuid4()
    check_id = uuid4()
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({habit_id: user_id}),
        clock=FakeClock(T0),
    )

    saved = await service.upsert(user_id, check_id, _edit(habit_id))

    assert saved.id == check_id
    assert saved.user_id == user_id
    assert saved.habit_id == habit_id
    assert saved.date == CHECK_DATE
    assert saved.deleted_at is None
    assert saved.server_updated_at == T0


async def test_upsert_rejects_missing_or_foreign_habit() -> None:
    alice = uuid4()
    bob = uuid4()
    bobs_habit = uuid4()
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({bobs_habit: bob}),
        clock=FakeClock(T0),
    )

    with pytest.raises(HabitCheckHabitNotFound):
        await service.upsert(alice, uuid4(), _edit(bobs_habit))

    with pytest.raises(HabitCheckHabitNotFound):
        await service.upsert(alice, uuid4(), _edit(uuid4()))


async def test_upsert_rejects_check_owned_by_another_user() -> None:
    alice = uuid4()
    bob = uuid4()
    alice_habit = uuid4()
    bob_habit = uuid4()
    check_id = uuid4()
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({alice_habit: alice, bob_habit: bob}),
        clock=FakeClock(T0),
    )
    await service.upsert(alice, check_id, _edit(alice_habit))

    with pytest.raises(HabitCheckNotFound):
        await service.upsert(bob, check_id, _edit(bob_habit, updated_at=T0 + timedelta(hours=1)))


async def test_upsert_ignores_older_and_equal_edits() -> None:
    user_id = uuid4()
    habit_id = uuid4()
    check_id = uuid4()
    clock = FakeClock(T0)
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({habit_id: user_id}),
        clock=clock,
    )
    deleted_at = T0 + timedelta(minutes=1)
    await service.upsert(
        user_id,
        check_id,
        _edit(habit_id, updated_at=deleted_at, deleted_at=deleted_at),
    )

    clock.current = T0 + timedelta(minutes=5)
    older = await service.upsert(user_id, check_id, _edit(habit_id, updated_at=T0, deleted_at=None))
    tie = await service.upsert(
        user_id, check_id, _edit(habit_id, updated_at=deleted_at, deleted_at=None)
    )

    assert older.deleted_at == deleted_at
    assert older.server_updated_at == T0
    assert tie.deleted_at == deleted_at
    assert tie.server_updated_at == T0


async def test_upsert_rejects_duplicate_check_for_same_habit_and_date() -> None:
    user_id = uuid4()
    habit_id = uuid4()
    first_id = uuid4()
    second_id = uuid4()
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({habit_id: user_id}),
        clock=FakeClock(T0),
    )
    await service.upsert(user_id, first_id, _edit(habit_id))

    with pytest.raises(HabitCheckAlreadyExists):
        await service.upsert(user_id, second_id, _edit(habit_id))

    updated_same = await service.upsert(
        user_id,
        first_id,
        _edit(
            habit_id,
            updated_at=T0 + timedelta(minutes=1),
            deleted_at=T0 + timedelta(minutes=1),
        ),
    )
    assert updated_same.id == first_id
    assert updated_same.deleted_at == T0 + timedelta(minutes=1)


async def test_changes_since_returns_delta_and_preserves_cursor_when_empty() -> None:
    user_id = uuid4()
    habit_id = uuid4()
    clock = FakeClock(T0)
    service = HabitCheckService(
        checks=FakeHabitCheckRepository(),
        habits=FakeHabitLookup({habit_id: user_id}),
        clock=clock,
    )

    empty = await service.changes_since(user_id, T0)
    assert empty.habit_checks == []
    assert empty.cursor == T0

    first_id = uuid4()
    await service.upsert(user_id, first_id, _edit(habit_id))
    first_pull = await service.changes_since(user_id, None)
    assert [c.id for c in first_pull.habit_checks] == [first_id]

    clock.current = T0 + timedelta(minutes=10)
    second_id = uuid4()
    await service.upsert(
        user_id,
        second_id,
        _edit(
            habit_id,
            check_date=CHECK_DATE + timedelta(days=1),
            updated_at=clock.current,
            deleted_at=clock.current,
        ),
    )
    second_pull = await service.changes_since(user_id, first_pull.cursor)
    assert [c.id for c in second_pull.habit_checks] == [second_id]
    assert second_pull.cursor == clock.current
