from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.goals.domain import Goal, GoalCreate, GoalEdit, GoalPatch, GoalStatus
from app.goals.errors import GoalAreaNotFound, GoalNotFound, InvalidGoalData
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

    async def get_active(self, goal_id: UUID, user_id: UUID) -> Goal | None:
        goal = self.goals.get(goal_id)
        if goal is None or goal.user_id != user_id or goal.deleted_at is not None:
            return None
        return goal

    async def list_active(
        self,
        user_id: UUID,
        *,
        area_id: UUID | None = None,
        status: GoalStatus | None = None,
    ) -> list[Goal]:
        items = [
            g
            for g in self.goals.values()
            if g.user_id == user_id
            and g.deleted_at is None
            and (area_id is None or g.area_id == area_id)
            and (status is None or g.status == status)
        ]
        return sorted(items, key=lambda g: (g.updated_at, g.id), reverse=True)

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
        self.deleted: set[UUID] = set()

    async def exists_for_user(self, user_id: UUID, area_id: UUID) -> bool:
        return self.owned.get(area_id) == user_id

    async def active_exists_for_user(self, user_id: UUID, area_id: UUID) -> bool:
        return self.owned.get(area_id) == user_id and area_id not in self.deleted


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


async def test_create_update_progress_status_and_soft_delete() -> None:
    user_id = uuid4()
    area_id = uuid4()
    other_area = uuid4()
    clock = FakeClock(T0)
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id, other_area: user_id}),
        clock=clock,
    )

    created = await service.create(
        user_id,
        GoalCreate(
            area_id=area_id,
            title="  Correr 10k  ",
            why="Salud",
            target_date=date(2027, 6, 1),
            metric_current=2.0,
            metric_target=10.0,
            metric_unit="  km ",
            weekly_hours_target=4.0,
        ),
    )
    assert created.title == "Correr 10k"
    assert created.metric_unit == "km"
    assert created.status == GoalStatus.ACTIVE
    assert created.updated_at == T0
    assert created.server_updated_at == T0

    clock.current = T0 + timedelta(minutes=1)
    updated = await service.update(
        user_id,
        created.id,
        GoalPatch(area_id=other_area, title="Correr 21k"),
    )
    assert updated.area_id == other_area
    assert updated.title == "Correr 21k"
    assert updated.why == "Salud"
    assert updated.metric_target == 10.0
    assert updated.updated_at == clock.current
    assert updated.server_updated_at == clock.current

    clock.current = T0 + timedelta(minutes=2)
    progressed = await service.record_progress(user_id, created.id, 7.5)
    assert progressed.metric_current == 7.5
    assert progressed.updated_at == clock.current

    clock.current = T0 + timedelta(minutes=3)
    completed = await service.set_status(user_id, created.id, GoalStatus.COMPLETED)
    assert completed.status == GoalStatus.COMPLETED
    assert completed.updated_at == clock.current

    clock.current = T0 + timedelta(minutes=4)
    deleted = await service.soft_delete(user_id, created.id)
    assert deleted.deleted_at == clock.current
    assert await service.list_active(user_id) == []
    with pytest.raises(GoalNotFound):
        await service.get_active(user_id, created.id)


async def test_create_and_update_validate_goal_fields() -> None:
    user_id = uuid4()
    area_id = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=FakeClock(T0),
    )

    with pytest.raises(InvalidGoalData):
        await service.create(
            user_id,
            GoalCreate(
                area_id=area_id,
                title="   ",
                why=None,
                target_date=None,
                metric_current=0,
                metric_target=10,
                metric_unit="km",
                weekly_hours_target=1,
            ),
        )

    with pytest.raises(InvalidGoalData):
        await service.create(
            user_id,
            GoalCreate(
                area_id=area_id,
                title="Valid",
                why=None,
                target_date=None,
                metric_current=0,
                metric_target=0,
                metric_unit="km",
                weekly_hours_target=1,
            ),
        )

    created = await service.create(
        user_id,
        GoalCreate(
            area_id=area_id,
            title="Valid",
            why=None,
            target_date=None,
            metric_current=0,
            metric_target=10,
            metric_unit="km",
            weekly_hours_target=1,
        ),
    )

    with pytest.raises(InvalidGoalData):
        await service.record_progress(user_id, created.id, -1)


async def test_upsert_accepts_goal_without_metric() -> None:
    user_id = uuid4()
    area_id = uuid4()
    goal_id = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=FakeClock(T0),
    )

    saved = await service.upsert(
        user_id,
        goal_id,
        GoalEdit(
            area_id=area_id,
            title="Conseguir un segundo trabajo",
            why=None,
            target_date=None,
            metric_current=None,
            metric_target=None,
            metric_unit=None,
            weekly_hours_target=6.0,
            status=GoalStatus.ACTIVE,
            updated_at=T0,
            deleted_at=None,
        ),
    )

    assert saved.metric_current is None
    assert saved.metric_target is None
    assert saved.metric_unit is None


async def test_create_and_update_goal_without_metric() -> None:
    user_id = uuid4()
    area_id = uuid4()
    clock = FakeClock(T0)
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=clock,
    )

    created = await service.create(
        user_id,
        GoalCreate(
            area_id=area_id,
            title="Conseguir un segundo trabajo",
            why=None,
            target_date=None,
            metric_current=None,
            metric_target=None,
            metric_unit=None,
            weekly_hours_target=6.0,
        ),
    )
    assert created.metric_current is None
    assert created.metric_target is None
    assert created.metric_unit is None

    clock.current = T0 + timedelta(minutes=1)
    updated_title = await service.update(
        user_id,
        created.id,
        GoalPatch(title="Conseguir segundo trabajo remoto"),
    )
    assert updated_title.title == "Conseguir segundo trabajo remoto"
    assert updated_title.metric_current is None
    assert updated_title.metric_target is None
    assert updated_title.metric_unit is None

    clock.current = T0 + timedelta(minutes=2)
    with_metric = await service.update(
        user_id,
        created.id,
        GoalPatch(metric_current=1, metric_target=5, metric_unit="ofertas"),
    )
    assert with_metric.metric_current == 1.0
    assert with_metric.metric_target == 5.0
    assert with_metric.metric_unit == "ofertas"


async def test_record_progress_rejects_goal_without_metric() -> None:
    user_id = uuid4()
    area_id = uuid4()
    service = GoalService(
        goals=FakeGoalRepository(),
        areas=FakeAreaLookup({area_id: user_id}),
        clock=FakeClock(T0),
    )
    created = await service.create(
        user_id,
        GoalCreate(
            area_id=area_id,
            title="Conseguir un segundo trabajo",
            why=None,
            target_date=None,
            metric_current=None,
            metric_target=None,
            metric_unit=None,
            weekly_hours_target=6.0,
        ),
    )

    with pytest.raises(InvalidGoalData, match="without a metric"):
        await service.record_progress(user_id, created.id, 1.0)

    stored = await service.get_active(user_id, created.id)
    assert stored.metric_current is None
    assert stored.metric_target is None
    assert stored.metric_unit is None
