from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

from app.time_entries.domain import TimeEntry, TimeEntryWriteData, matches_immutable_fields

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def test_matches_immutable_fields_compares_instants_across_timezones() -> None:
    goal_id = uuid4()
    block_id = uuid4()
    existing = TimeEntry(
        id=uuid4(),
        user_id=uuid4(),
        started_at=T0,
        ended_at=T0 + timedelta(minutes=30),
        goal_id=goal_id,
        block_id=block_id,
        updated_at=T0,
        deleted_at=None,
        server_updated_at=T0,
    )
    tz_minus_4 = timezone(timedelta(hours=-4))
    same_in_other_tz = TimeEntryWriteData(
        started_at=T0.astimezone(tz_minus_4),
        ended_at=(T0 + timedelta(minutes=30)).astimezone(tz_minus_4),
        goal_id=goal_id,
        block_id=block_id,
        updated_at=T0 + timedelta(minutes=5),
        deleted_at=T0 + timedelta(minutes=5),
    )

    assert matches_immutable_fields(existing, same_in_other_tz) is True
