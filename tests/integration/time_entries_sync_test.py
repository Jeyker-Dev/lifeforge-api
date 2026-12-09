import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.passwords import PasswordHasher
from app.config import Settings
from app.main import create_app

TEST_JWT_SECRET = "test-secret-key-with-at-least-32-chars"
T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
BLOCK_DATE = date(2026, 11, 28)
PASSWORD = "correct-horse-12"


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


@pytest.fixture
async def migrated_db_url(test_database_url: str, ensure_test_database: None) -> AsyncIterator[str]:
    _ = ensure_test_database
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", test_database_url)
    await asyncio.to_thread(command.upgrade, cfg, "head")

    engine = create_async_engine(test_database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE time_entries, time_blocks, goal_actions, goals, areas, "
                    "refresh_tokens, users CASCADE"
                )
            )
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE time_entries, time_blocks, goal_actions, goals, areas, "
                    "refresh_tokens, users CASCADE"
                )
            )
        await engine.dispose()


async def _insert_user(database_url: str, email: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, password_hash, is_active, created_at, updated_at) "
                    "VALUES (:id, :email, :password_hash, true, :now, :now)"
                ),
                {
                    "id": str(uuid4()),
                    "email": email,
                    "password_hash": PasswordHasher().hash(PASSWORD),
                    "now": T0,
                },
            )
    finally:
        await engine.dispose()


@pytest.fixture
async def api(migrated_db_url: str) -> AsyncIterator[tuple[AsyncClient, FakeClock]]:
    await _insert_user(migrated_db_url, "alice@example.com")
    await _insert_user(migrated_db_url, "bob@example.com")
    clock = FakeClock(T0)
    settings = Settings(
        _env_file=None,
        database_url=migrated_db_url,
        jwt_secret=SecretStr(TEST_JWT_SECRET),
    )
    application = create_app(settings=settings, clock=clock)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client,
    ):
        yield client, clock


async def _auth(client: AsyncClient, email: str = "alice@example.com") -> dict[str, str]:
    response = await client.post("/auth/token", data={"username": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_goal(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    deleted_at: datetime | None = None,
) -> str:
    area_id = str(uuid4())
    area_resp = await client.put(
        f"/areas/{area_id}",
        json={
            "name": "Career",
            "color": "#E07A5F",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert area_resp.status_code == 200

    goal_id = str(uuid4())
    goal_resp = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Ship Phase 2",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 10,
            "metric_unit": "tasks",
            "weekly_hours_target": 8,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": deleted_at.isoformat() if deleted_at else None,
        },
        headers=headers,
    )
    assert goal_resp.status_code == 200
    return goal_id


async def _create_block(
    client: AsyncClient,
    headers: dict[str, str],
    goal_id: str,
) -> str:
    block_id = str(uuid4())
    resp = await client.put(
        f"/time-blocks/{block_id}",
        json={
            "date": BLOCK_DATE.isoformat(),
            "start_at": T0.isoformat(),
            "end_at": (T0 + timedelta(hours=1)).isoformat(),
            "kind": "goal",
            "goal_id": goal_id,
            "goal_action_id": None,
            "protected_kind": None,
            "title": "Deep work",
            "note": None,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    return block_id


def _entry_payload(
    *,
    started_at: datetime = T0,
    ended_at: datetime | None = None,
    updated_at: datetime | None = None,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    resolved_end = ended_at if ended_at is not None else started_at + timedelta(minutes=45)
    resolved_updated = updated_at if updated_at is not None else resolved_end
    body: dict[str, Any] = {
        "started_at": started_at.isoformat(),
        "ended_at": resolved_end.isoformat(),
        "goal_id": None,
        "block_id": None,
        "updated_at": resolved_updated.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def test_put_and_pull_creates_time_entries_and_allows_overlaps(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id = await _create_goal(client, headers)
    block_id = await _create_block(client, headers, goal_id)
    entry_1_id = str(uuid4())
    entry_2_id = str(uuid4())

    first = await client.put(
        f"/time-entries/{entry_1_id}",
        json=_entry_payload(goal_id=goal_id, block_id=block_id),
        headers=headers,
    )
    assert first.status_code == 200
    body = first.json()
    assert body["id"] == entry_1_id
    assert datetime.fromisoformat(body["started_at"]) == T0
    assert datetime.fromisoformat(body["ended_at"]) == T0 + timedelta(minutes=45)
    assert body["goal_id"] == goal_id
    assert body["block_id"] == block_id
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0

    first_pull = await client.get("/time-entries", headers=headers)
    assert first_pull.status_code == 200
    assert [e["id"] for e in first_pull.json()["time_entries"]] == [entry_1_id]
    cursor = first_pull.json()["cursor"]
    assert datetime.fromisoformat(cursor) == T0

    # Overlapping entry without block or goal is accepted (A2, S3).
    clock.current = T0 + timedelta(minutes=10)
    second = await client.put(
        f"/time-entries/{entry_2_id}",
        json=_entry_payload(
            started_at=T0 + timedelta(minutes=15),
            ended_at=T0 + timedelta(minutes=60),
            goal_id=None,
            block_id=None,
        ),
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["goal_id"] is None
    assert second.json()["block_id"] is None
    assert datetime.fromisoformat(second.json()["server_updated_at"]) == clock.current

    incremental = await client.get("/time-entries", params={"since": cursor}, headers=headers)
    assert incremental.status_code == 200
    assert [e["id"] for e in incremental.json()["time_entries"]] == [entry_2_id]
    assert datetime.fromisoformat(incremental.json()["cursor"]) == clock.current

    no_changes = await client.get(
        "/time-entries",
        params={"since": incremental.json()["cursor"]},
        headers=headers,
    )
    assert no_changes.status_code == 200
    assert no_changes.json()["time_entries"] == []
    assert datetime.fromisoformat(no_changes.json()["cursor"]) == clock.current


async def test_time_entries_require_authentication(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api

    listing = await client.get("/time-entries")
    write = await client.put(f"/time-entries/{uuid4()}", json=_entry_payload())

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_modify_their_own_time_entries(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    entry_id = str(uuid4())
    created = await client.put(
        f"/time-entries/{entry_id}",
        json=_entry_payload(),
        headers=alice,
    )
    assert created.status_code == 200

    bob_listing = await client.get("/time-entries", headers=bob)
    bob_write = await client.put(
        f"/time-entries/{entry_id}",
        json=_entry_payload(deleted_at=T0 + timedelta(hours=1)),
        headers=bob,
    )
    alice_listing = await client.get("/time-entries", headers=alice)

    assert bob_listing.status_code == 200
    assert bob_listing.json()["time_entries"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Time entry not found"}
    assert len(alice_listing.json()["time_entries"]) == 1
    assert alice_listing.json()["time_entries"][0]["deleted_at"] is None


async def test_updating_existing_time_entry_is_rejected(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id = await _create_goal(client, headers)
    block_id = await _create_block(client, headers, goal_id)
    entry_id = str(uuid4())

    created = await client.put(
        f"/time-entries/{entry_id}",
        json=_entry_payload(goal_id=goal_id, block_id=block_id),
        headers=headers,
    )
    assert created.status_code == 200

    clock.current = T0 + timedelta(minutes=10)
    mutations = [
        _entry_payload(
            started_at=T0 + timedelta(minutes=5),
            ended_at=T0 + timedelta(minutes=45),
            goal_id=goal_id,
            block_id=block_id,
            updated_at=T0 + timedelta(hours=1),
        ),
        _entry_payload(
            started_at=T0,
            ended_at=T0 + timedelta(minutes=50),
            goal_id=goal_id,
            block_id=block_id,
            updated_at=T0 + timedelta(hours=1),
        ),
        _entry_payload(
            goal_id=None,
            block_id=block_id,
            updated_at=T0 + timedelta(hours=1),
        ),
        _entry_payload(
            goal_id=goal_id,
            block_id=None,
            updated_at=T0 + timedelta(hours=1),
        ),
        _entry_payload(
            ended_at=T0 + timedelta(minutes=50),
            goal_id=goal_id,
            block_id=block_id,
            updated_at=T0 + timedelta(hours=1),
            deleted_at=T0 + timedelta(hours=1),
        ),
    ]

    for payload in mutations:
        response = await client.put(f"/time-entries/{entry_id}", json=payload, headers=headers)
        assert response.status_code == 409
        assert response.json() == {
            "detail": "Time entries are immutable and can only be soft-deleted"
        }

    persisted = (await client.get("/time-entries", headers=headers)).json()["time_entries"]
    assert len(persisted) == 1
    assert persisted[0] == created.json()


async def test_soft_deleting_existing_time_entry_is_accepted_and_cannot_be_undone(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    entry_id = str(uuid4())
    initial_payload = _entry_payload()
    created = await client.put(f"/time-entries/{entry_id}", json=initial_payload, headers=headers)
    assert created.status_code == 200
    cursor_before = created.json()["server_updated_at"]

    clock.current = T0 + timedelta(minutes=5)
    deleted_at = T0 + timedelta(minutes=50)
    deleted = await client.put(
        f"/time-entries/{entry_id}",
        json=_entry_payload(updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )
    assert deleted.status_code == 200
    assert datetime.fromisoformat(deleted.json()["deleted_at"]) == deleted_at
    assert datetime.fromisoformat(deleted.json()["server_updated_at"]) == clock.current

    pull = await client.get("/time-entries", params={"since": cursor_before}, headers=headers)
    assert pull.status_code == 200
    assert len(pull.json()["time_entries"]) == 1
    assert datetime.fromisoformat(pull.json()["time_entries"][0]["deleted_at"]) == deleted_at

    # Un-deleting is rejected.
    undelete = await client.put(
        f"/time-entries/{entry_id}",
        json=_entry_payload(updated_at=deleted_at + timedelta(minutes=5), deleted_at=None),
        headers=headers,
    )
    assert undelete.status_code == 409
    assert undelete.json() == {"detail": "Time entries are immutable and can only be soft-deleted"}

    after = (await client.get("/time-entries", headers=headers)).json()["time_entries"]
    assert datetime.fromisoformat(after[0]["deleted_at"]) == deleted_at


async def test_idempotent_resend_of_time_entry_returns_stored_entry_unchanged(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id = await _create_goal(client, headers)
    entry_id = str(uuid4())
    payload = _entry_payload(goal_id=goal_id)

    created = await client.put(f"/time-entries/{entry_id}", json=payload, headers=headers)
    assert created.status_code == 200

    clock.current = T0 + timedelta(minutes=5)
    resent = await client.put(f"/time-entries/{entry_id}", json=payload, headers=headers)
    assert resent.status_code == 200
    assert resent.json() == created.json()

    # Also idempotent after soft-delete.
    deleted_at = T0 + timedelta(hours=1)
    delete_payload = _entry_payload(goal_id=goal_id, updated_at=deleted_at, deleted_at=deleted_at)
    deleted = await client.put(f"/time-entries/{entry_id}", json=delete_payload, headers=headers)
    assert deleted.status_code == 200

    clock.current = T0 + timedelta(minutes=10)
    resent_deleted = await client.put(
        f"/time-entries/{entry_id}",
        json=delete_payload,
        headers=headers,
    )
    assert resent_deleted.status_code == 200
    assert resent_deleted.json() == deleted.json()


async def test_invalid_time_entry_payload_and_foreign_refs_are_rejected(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal = await _create_goal(client, alice)
    alice_block = await _create_block(client, alice, alice_goal)
    deleted_goal = await _create_goal(client, alice, deleted_at=T0)

    bad_range_equal = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(started_at=T0, ended_at=T0),
        headers=alice,
    )
    bad_range_before = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(started_at=T0, ended_at=T0 - timedelta(minutes=1)),
        headers=alice,
    )
    naive_ts = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(started_at=T0, ended_at=T0 + timedelta(minutes=10))
        | {"started_at": "2026-11-28T09:00:00"},
        headers=alice,
    )
    missing_goal = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(goal_id=str(uuid4())),
        headers=alice,
    )
    foreign_goal = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(goal_id=alice_goal),
        headers=bob,
    )
    missing_block = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(block_id=str(uuid4())),
        headers=alice,
    )
    foreign_block = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(block_id=alice_block),
        headers=bob,
    )

    assert bad_range_equal.status_code == 422
    assert bad_range_before.status_code == 422
    assert naive_ts.status_code == 422
    assert missing_goal.status_code == 422
    assert missing_goal.json() == {"detail": "Goal not found"}
    assert foreign_goal.status_code == 422
    assert foreign_goal.json() == {"detail": "Goal not found"}
    assert missing_block.status_code == 422
    assert missing_block.json() == {"detail": "Time block not found"}
    assert foreign_block.status_code == 422
    assert foreign_block.json() == {"detail": "Time block not found"}
    assert (await client.get("/time-entries", headers=alice)).json()["time_entries"] == []
    assert (await client.get("/time-entries", headers=bob)).json()["time_entries"] == []

    # Entry referencing a soft-deleted goal of the same user is accepted (S7: entries are kept).
    on_deleted_goal = await client.put(
        f"/time-entries/{uuid4()}",
        json=_entry_payload(goal_id=deleted_goal),
        headers=alice,
    )
    assert on_deleted_goal.status_code == 200
    assert on_deleted_goal.json()["goal_id"] == deleted_goal
