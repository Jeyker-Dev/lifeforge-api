from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.goal_actions.domain import GoalAction, GoalActionEdit, GoalActionKind
from app.goal_actions.errors import ActionGoalNotFound, GoalActionNotFound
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

    async def save(self, action: GoalAction) -> GoalAction:
        self.actions[action.id] = action
        return action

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

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        return self.owned.get(goal_id) == user_id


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
