from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from app.goals.domain import Goal, GoalStatus, should_apply

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def _goal(updated_at: datetime) -> Goal:
    return Goal(
        id=uuid4(),
        user_id=uuid4(),
        area_id=uuid4(),
        title="Conseguir trabajo",
        why="Estabilidad y crecimiento profesional",
        target_date=date(2027, 3, 1),
        metric_current=3.0,
        metric_target=10.0,
        metric_unit="entrevistas",
        weekly_hours_target=8.0,
        status=GoalStatus.ACTIVE,
        updated_at=updated_at,
        deleted_at=None,
        server_updated_at=T0,
    )


def test_new_goal_is_always_applied() -> None:
    assert should_apply(existing=None, incoming_updated_at=T0) is True


def test_newer_edit_wins() -> None:
    existing = _goal(updated_at=T0)

    assert should_apply(existing=existing, incoming_updated_at=T0 + timedelta(seconds=1))


def test_older_edit_loses() -> None:
    existing = _goal(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0 - timedelta(seconds=1))


def test_same_timestamp_keeps_the_stored_version() -> None:
    existing = _goal(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0)
