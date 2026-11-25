from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.goal_actions.domain import GoalAction, GoalActionKind, should_apply

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def _action(updated_at: datetime) -> GoalAction:
    return GoalAction(
        id=uuid4(),
        user_id=uuid4(),
        goal_id=uuid4(),
        title="Actualizar CV",
        kind=GoalActionKind.TASK,
        done=False,
        position=0,
        updated_at=updated_at,
        deleted_at=None,
        server_updated_at=T0,
    )


def test_new_goal_action_is_always_applied() -> None:
    assert should_apply(existing=None, incoming_updated_at=T0) is True


def test_newer_edit_wins() -> None:
    existing = _action(updated_at=T0)

    assert should_apply(existing=existing, incoming_updated_at=T0 + timedelta(seconds=1))


def test_older_edit_loses() -> None:
    existing = _action(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0 - timedelta(seconds=1))


def test_same_timestamp_keeps_the_stored_version() -> None:
    existing = _action(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0)
