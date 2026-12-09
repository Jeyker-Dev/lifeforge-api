from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.habits.domain import Habit, HabitEdit, HabitStatus
from app.habits.errors import HabitGoalNotFound, HabitNotFound, InvalidHabitData
from app.habits.service import HabitService

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeHabitRepository:
    def __init__(self) -> None:
        self.habits: dict[UUID, Habit] = {}

    async def get(self, habit_id: UUID) -> Habit | None:
        return self.habits.get(habit_id)

    async def exists_for_user(self, habit_id: UUID, user_id: UUID) -> bool:
        habit = self.habits.get(habit_id)
        return habit is not None and habit.user_id == user_id

    async def save(self, habit: Habit) -> Habit:
        self.habits[habit.id] = habit
        return habit

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Habit]:
        items = [
            habit
            for habit in self.habits.values()
            if habit.user_id == user_id and (since is None or habit.server_updated_at > since)
        ]
        return sorted(items, key=lambda h: (h.server_updated_at, h.id))


class FakeGoalLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id


def _edit(
    goal_id: UUID,
    *,
    title: str = "Salir a correr",
    updated_at: datetime = T0,
    **overrides: Any,
) -> HabitEdit:
    base = HabitEdit(
        goal_id=goal_id,
        title=title,
        frequency_per_week=3,
        reminder_time="07:30",
        status=HabitStatus.ACTIVE,
        updated_at=updated_at,
        deleted_at=None,
    )
    return replace(base, **overrides)


async def test_upsert_creates_habit_when_goal_belongs_to_user() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    habit_id = uuid4()
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=FakeClock(T0),
    )

    saved = await service.upsert(user_id, habit_id, _edit(goal_id, title="  Salir a correr  "))

    assert saved.id == habit_id
    assert saved.user_id == user_id
    assert saved.goal_id == goal_id
    assert saved.title == "Salir a correr"
    assert saved.frequency_per_week == 3
    assert saved.reminder_time == "07:30"
    assert saved.status is HabitStatus.ACTIVE
    assert saved.server_updated_at == T0


async def test_upsert_rejects_missing_or_foreign_goal() -> None:
    alice = uuid4()
    bob = uuid4()
    bobs_goal = uuid4()
    missing_goal = uuid4()
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({bobs_goal: bob}),
        clock=FakeClock(T0),
    )

    with pytest.raises(HabitGoalNotFound):
        await service.upsert(alice, uuid4(), _edit(bobs_goal))

    with pytest.raises(HabitGoalNotFound):
        await service.upsert(alice, uuid4(), _edit(missing_goal))


async def test_upsert_rejects_habit_owned_by_another_user() -> None:
    alice = uuid4()
    bob = uuid4()
    alice_goal = uuid4()
    bob_goal = uuid4()
    habit_id = uuid4()
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({alice_goal: alice, bob_goal: bob}),
        clock=FakeClock(T0),
    )
    await service.upsert(alice, habit_id, _edit(alice_goal))

    with pytest.raises(HabitNotFound):
        await service.upsert(bob, habit_id, _edit(bob_goal, updated_at=T0 + timedelta(hours=1)))


async def test_upsert_ignores_older_and_equal_edits() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    habit_id = uuid4()
    clock = FakeClock(T0)
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=clock,
    )
    await service.upsert(user_id, habit_id, _edit(goal_id, title="Actual", updated_at=T0))

    clock.current = T0 + timedelta(minutes=5)
    older = await service.upsert(
        user_id,
        habit_id,
        _edit(goal_id, title="Vieja", updated_at=T0 - timedelta(seconds=1)),
    )
    tie = await service.upsert(user_id, habit_id, _edit(goal_id, title="Empate", updated_at=T0))

    assert older.title == "Actual"
    assert older.server_updated_at == T0
    assert tie.title == "Actual"
    assert tie.server_updated_at == T0


@pytest.mark.parametrize(
    ("title", "frequency_per_week", "reminder_time"),
    [
        ("   ", 3, None),
        ("x" * 201, 3, None),
        ("Leer", 0, None),
        ("Leer", 8, None),
        ("Leer", 3, "8:30"),
        ("Leer", 3, "24:00"),
        ("Leer", 3, "12:60"),
    ],
)
async def test_upsert_validates_habit_fields(
    title: str,
    frequency_per_week: int,
    reminder_time: str | None,
) -> None:
    user_id = uuid4()
    goal_id = uuid4()
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=FakeClock(T0),
    )

    with pytest.raises(InvalidHabitData):
        await service.upsert(
            user_id,
            uuid4(),
            _edit(
                goal_id,
                title=title,
                frequency_per_week=frequency_per_week,
                reminder_time=reminder_time,
            ),
        )


async def test_changes_since_returns_delta_and_preserves_cursor_when_empty() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    clock = FakeClock(T0)
    service = HabitService(
        habits=FakeHabitRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=clock,
    )

    empty = await service.changes_since(user_id, T0)
    assert empty.habits == []
    assert empty.cursor == T0

    first_id = uuid4()
    await service.upsert(user_id, first_id, _edit(goal_id, title="Primero"))
    first_pull = await service.changes_since(user_id, None)
    assert [h.id for h in first_pull.habits] == [first_id]
    assert first_pull.cursor == T0

    clock.current = T0 + timedelta(minutes=10)
    second_id = uuid4()
    await service.upsert(
        user_id,
        second_id,
        _edit(goal_id, title="Borrado", updated_at=clock.current, deleted_at=clock.current),
    )
    second_pull = await service.changes_since(user_id, first_pull.cursor)
    assert [h.id for h in second_pull.habits] == [second_id]
    assert second_pull.cursor == clock.current
