from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.goals.domain import Goal, GoalEdit, GoalStatus
from app.goals.errors import GoalAreaNotFound, GoalNotFound
from app.goals.service import GoalService

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeGoalRepository:
    def __init__(self) -> None:
        self.goals: dict[UUID, Goal] = {}

    async def get(self, goal_id: UUID) -> Goal | None:
        return self.goals.get(goal_id)

    async def exists_for_user(self, goal_id: UUID, user_id: UUID) -> bool:
        goal = self.goals.get(goal_id)
        return goal is not None and goal.user_id == user_id

    async def save(self, goal: Goal) -> Goal:
        self.goals[goal.id] = goal
        return goal

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Goal]:
        items = [
            goal
            for goal in self.goals.values()
            if goal.user_id == user_id and (since is None or goal.server_updated_at > since)
        ]
        return sorted(items, key=lambda g: (g.server_updated_at, g.id))


class FakeAreaLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}

    async def exists_for_user(self, user_id: UUID, area_id: UUID) -> bool:
        return self.owned.get(area_id) == user_id


def _edit(
    area_id: UUID,
    *,
    title: str = "Conseguir trabajo",
    updated_at: datetime = T0,
) -> GoalEdit:
    return GoalEdit(
        area_id=area_id,
        title=title,
        why="Crecer profesionalmente",
        target_date=date(2027, 3, 1),
        metric_current=3.0,
        metric_target=10.0,
        metric_unit="entrevistas",
        weekly_hours_target=8.0,
        status=GoalStatus.ACTIVE,
        updated_at=updated_at,
        deleted_at=None,
    )


async def test_upsert_creates_goal_when_area_belongs_to_user() -> None:
    user_id = uuid4()
    area_id = uuid4()
    goal_id = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=FakeClock(T0),
    )

    saved = await service.upsert(user_id, goal_id, _edit(area_id))

    assert saved.id == goal_id
    assert saved.user_id == user_id
    assert saved.area_id == area_id
    assert saved.server_updated_at == T0


async def test_upsert_rejects_missing_or_foreign_area() -> None:
    alice = uuid4()
    bob = uuid4()
    bobs_area = uuid4()
    missing_area = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({bobs_area: bob}),
        clock=FakeClock(T0),
    )

    with pytest.raises(GoalAreaNotFound):
        await service.upsert(alice, uuid4(), _edit(bobs_area))

    with pytest.raises(GoalAreaNotFound):
        await service.upsert(alice, uuid4(), _edit(missing_area))


async def test_upsert_rejects_goal_owned_by_another_user() -> None:
    alice = uuid4()
    bob = uuid4()
    alice_area = uuid4()
    bob_area = uuid4()
    goal_id = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({alice_area: alice, bob_area: bob}),
        clock=FakeClock(T0),
    )
    await service.upsert(alice, goal_id, _edit(alice_area))

    with pytest.raises(GoalNotFound):
        await service.upsert(bob, goal_id, _edit(bob_area, updated_at=T0 + timedelta(hours=1)))


async def test_upsert_ignores_older_and_equal_edits() -> None:
    user_id = uuid4()
    area_id = uuid4()
    goal_id = uuid4()
    clock = FakeClock(T0)
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=clock,
    )
    await service.upsert(user_id, goal_id, _edit(area_id, title="Actual", updated_at=T0))

    clock.current = T0 + timedelta(minutes=5)
    older = await service.upsert(
        user_id,
        goal_id,
        _edit(area_id, title="Vieja", updated_at=T0 - timedelta(seconds=1)),
    )
    tie = await service.upsert(user_id, goal_id, _edit(area_id, title="Empate", updated_at=T0))

    assert older.title == "Actual"
    assert older.server_updated_at == T0
    assert tie.title == "Actual"
    assert tie.server_updated_at == T0
