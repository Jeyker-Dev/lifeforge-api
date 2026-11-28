from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.goal_actions.domain import GoalAction, GoalActionEdit, GoalActionKind
from app.goal_actions.errors import ActionGoalNotFound, GoalActionNotFound, InvalidGoalActionData
from app.goal_actions.service import GoalActionService

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeGoalActionRepository:
    def __init__(self) -> None:
        self.actions: dict[UUID, GoalAction] = {}

    async def get(self, action_id: UUID) -> GoalAction | None:
        return self.actions.get(action_id)

    async def get_active(self, action_id: UUID, user_id: UUID) -> GoalAction | None:
        action = self.actions.get(action_id)
        if action is None or action.user_id != user_id or action.deleted_at is not None:
            return None
        return action

    async def get_goal_id_for_user(self, action_id: UUID, user_id: UUID) -> UUID | None:
        action = self.actions.get(action_id)
        if action is None or action.user_id != user_id:
            return None
        return action.goal_id

    async def list_for_goal(self, goal_id: UUID, user_id: UUID) -> list[GoalAction]:
        items = [
            a
            for a in self.actions.values()
            if a.user_id == user_id and a.goal_id == goal_id and a.deleted_at is None
        ]
        return sorted(items, key=lambda a: (a.position, a.id))

    async def save(self, action: GoalAction) -> GoalAction:
        self.actions[action.id] = action
        return action

    async def save_many(self, actions: list[GoalAction]) -> list[GoalAction]:
        for action in actions:
            self.actions[action.id] = action
        return actions

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[GoalAction]:
        items = [
            action
            for action in self.actions.values()
            if action.user_id == user_id and (since is None or action.server_updated_at > since)
        ]
        return sorted(items, key=lambda a: (a.server_updated_at, a.id))


class FakeGoalLookup:
    def __init__(self, owned: dict[UUID, UUID] | None = None) -> None:
        self.owned = owned or {}
        self.deleted: set[UUID] = set()

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id

    async def active_exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id and goal_id not in self.deleted


def _edit(
    goal_id: UUID,
    *,
    title: str = "Actualizar CV",
    updated_at: datetime = T0,
) -> GoalActionEdit:
    return GoalActionEdit(
        goal_id=goal_id,
        title=title,
        kind=GoalActionKind.TASK,
        done=False,
        position=0,
        updated_at=updated_at,
        deleted_at=None,
    )


async def test_upsert_creates_action_when_goal_belongs_to_user() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    action_id = uuid4()
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=FakeClock(T0),
    )

    saved = await service.upsert(user_id, action_id, _edit(goal_id))

    assert saved.id == action_id
    assert saved.user_id == user_id
    assert saved.goal_id == goal_id
    assert saved.server_updated_at == T0


async def test_upsert_rejects_missing_or_foreign_goal() -> None:
    alice = uuid4()
    bob = uuid4()
    bobs_goal = uuid4()
    missing_goal = uuid4()
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({bobs_goal: bob}),
        clock=FakeClock(T0),
    )

    with pytest.raises(ActionGoalNotFound):
        await service.upsert(alice, uuid4(), _edit(bobs_goal))

    with pytest.raises(ActionGoalNotFound):
        await service.upsert(alice, uuid4(), _edit(missing_goal))


async def test_upsert_rejects_action_owned_by_another_user() -> None:
    alice = uuid4()
    bob = uuid4()
    alice_goal = uuid4()
    bob_goal = uuid4()
    action_id = uuid4()
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({alice_goal: alice, bob_goal: bob}),
        clock=FakeClock(T0),
    )
    await service.upsert(alice, action_id, _edit(alice_goal))

    with pytest.raises(GoalActionNotFound):
        await service.upsert(bob, action_id, _edit(bob_goal, updated_at=T0 + timedelta(hours=1)))


async def test_upsert_ignores_older_and_equal_edits() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    action_id = uuid4()
    clock = FakeClock(T0)
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=clock,
    )
    await service.upsert(user_id, action_id, _edit(goal_id, title="Actual", updated_at=T0))

    clock.current = T0 + timedelta(minutes=5)
    older = await service.upsert(
        user_id,
        action_id,
        _edit(goal_id, title="Vieja", updated_at=T0 - timedelta(seconds=1)),
    )
    tie = await service.upsert(user_id, action_id, _edit(goal_id, title="Empate", updated_at=T0))

    assert older.title == "Actual"
    assert older.server_updated_at == T0
    assert tie.title == "Actual"
    assert tie.server_updated_at == T0


async def test_add_update_reorder_and_soft_delete() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    clock = FakeClock(T0)
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=clock,
    )

    a1 = await service.add(user_id, goal_id, "  First ", GoalActionKind.TASK)
    a2 = await service.add(user_id, goal_id, "Second", GoalActionKind.MILESTONE)
    a3 = await service.add(user_id, goal_id, "Third", GoalActionKind.TASK)
    assert [a.position for a in (a1, a2, a3)] == [0, 1, 2]
    assert a1.title == "First"
    assert a1.done is False

    clock.current = T0 + timedelta(minutes=1)
    updated = await service.update(user_id, a2.id, done=True)
    assert updated.done is True
    assert updated.title == "Second"
    assert updated.kind == GoalActionKind.MILESTONE
    assert updated.updated_at == clock.current

    clock.current = T0 + timedelta(minutes=2)
    reordered = await service.reorder(user_id, goal_id, [a3.id, a1.id, a2.id])
    assert [a.id for a in reordered] == [a3.id, a1.id, a2.id]
    assert [a.position for a in reordered] == [0, 1, 2]

    clock.current = T0 + timedelta(minutes=3)
    await service.soft_delete(user_id, a1.id)
    remaining = await service.list_for_goal(user_id, goal_id)
    assert [a.id for a in remaining] == [a3.id, a2.id]

    clock.current = T0 + timedelta(minutes=4)
    a4 = await service.add(user_id, goal_id, "Fourth", GoalActionKind.TASK)
    assert a4.position == 3


async def test_reorder_rejects_mismatched_ids_and_cascade_delete() -> None:
    user_id = uuid4()
    goal_id = uuid4()
    clock = FakeClock(T0)
    service = GoalActionService(
        actions=FakeGoalActionRepository(),
        goals=FakeGoalLookup({goal_id: user_id}),
        clock=clock,
    )
    a1 = await service.add(user_id, goal_id, "One", GoalActionKind.TASK)
    a2 = await service.add(user_id, goal_id, "Two", GoalActionKind.TASK)

    with pytest.raises(InvalidGoalActionData):
        await service.reorder(user_id, goal_id, [a1.id])

    with pytest.raises(InvalidGoalActionData):
        await service.reorder(user_id, goal_id, [a1.id, a1.id])

    with pytest.raises(InvalidGoalActionData):
        await service.reorder(user_id, goal_id, [a1.id, uuid4()])

    clock.current = T0 + timedelta(minutes=5)
    deleted = await service.soft_delete_for_goal(user_id, goal_id, clock.current)
    assert {a.id for a in deleted} == {a1.id, a2.id}
    assert all(a.deleted_at == clock.current for a in deleted)
    assert await service.list_for_goal(user_id, goal_id) == []
