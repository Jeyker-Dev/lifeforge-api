from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.areas.domain import Area, should_apply

T0 = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def _area(updated_at: datetime) -> Area:
    return Area(
        id=uuid4(),
        user_id=uuid4(),
        name="Salud",
        color="#E07A5F",
        position=0,
        updated_at=updated_at,
        deleted_at=None,
        server_updated_at=T0,
    )


def test_new_area_is_always_applied() -> None:
    assert should_apply(existing=None, incoming_updated_at=T0) is True


def test_newer_edit_wins() -> None:
    existing = _area(updated_at=T0)

    assert should_apply(existing=existing, incoming_updated_at=T0 + timedelta(seconds=1))


def test_older_edit_loses() -> None:
    existing = _area(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0 - timedelta(seconds=1))


def test_same_timestamp_keeps_the_stored_version() -> None:
    existing = _area(updated_at=T0)

    assert not should_apply(existing=existing, incoming_updated_at=T0)
