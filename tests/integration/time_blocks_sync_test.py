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


async def _create_area(client: AsyncClient, headers: dict[str, str]) -> str:
    area_id = str(uuid4())
    response = await client.put(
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
    assert response.status_code == 200
    return area_id


async def _create_goal(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    area_id: str | None = None,
    title: str = "Ship Phase 2",
    deleted_at: datetime | None = None,
) -> tuple[str, str]:
    resolved_area_id = area_id or await _create_area(client, headers)
    goal_id = str(uuid4())
    response = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": resolved_area_id,
            "title": title,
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
    assert response.status_code == 200
    return goal_id, resolved_area_id


async def _create_action(
    client: AsyncClient,
    headers: dict[str, str],
    goal_id: str,
    *,
    title: str = "Write sync API",
) -> str:
    action_id = str(uuid4())
    response = await client.put(
        f"/goal-actions/{action_id}",
        json={
            "goal_id": goal_id,
            "title": title,
            "kind": "task",
            "done": False,
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert response.status_code == 200
    return action_id


def _goal_block_payload(
    goal_id: str,
    *,
    start_at: datetime = T0,
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    end_at = overrides.pop("end_at", start_at + timedelta(hours=1))
    end_str = end_at.isoformat() if isinstance(end_at, datetime) else end_at
    body: dict[str, Any] = {
        "date": BLOCK_DATE.isoformat(),
        "start_at": start_at.isoformat(),
        "end_at": end_str,
        "kind": "goal",
        "goal_id": goal_id,
        "goal_action_id": None,
        "protected_kind": None,
        "title": "Deep work on API",
        "note": "Focus on tests",
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


def _protected_block_payload(
    *,
    start_at: datetime = T0 + timedelta(hours=2),
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    end_at = overrides.pop("end_at", start_at + timedelta(minutes=30))
    end_str = end_at.isoformat() if isinstance(end_at, datetime) else end_at
    body: dict[str, Any] = {
        "date": BLOCK_DATE.isoformat(),
        "start_at": start_at.isoformat(),
        "end_at": end_str,
        "kind": "protected",
        "goal_id": None,
        "goal_action_id": None,
        "protected_kind": "rest",
        "title": "Lunch break",
        "note": None,
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def test_put_and_pull_creates_goal_and_protected_time_blocks(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = await _create_action(client, headers, goal_id)
    goal_block_id = str(uuid4())
    protected_block_id = str(uuid4())

    first_write = await client.put(
        f"/time-blocks/{goal_block_id}",
        json=_goal_block_payload(goal_id, goal_action_id=action_id),
        headers=headers,
    )

    assert first_write.status_code == 200
    body = first_write.json()
    assert body["id"] == goal_block_id
    assert body["date"] == BLOCK_DATE.isoformat()
    assert datetime.fromisoformat(body["start_at"]) == T0
    assert datetime.fromisoformat(body["end_at"]) == T0 + timedelta(hours=1)
    assert body["kind"] == "goal"
    assert body["goal_id"] == goal_id
    assert body["goal_action_id"] == action_id
    assert body["protected_kind"] is None
    assert body["title"] == "Deep work on API"
    assert body["note"] == "Focus on tests"
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0

    first_pull = await client.get("/time-blocks", headers=headers)
    assert first_pull.status_code == 200
    assert [b["id"] for b in first_pull.json()["time_blocks"]] == [goal_block_id]
    cursor = first_pull.json()["cursor"]
    assert datetime.fromisoformat(cursor) == T0

    clock.current = T0 + timedelta(minutes=10)
    second_write = await client.put(
        f"/time-blocks/{protected_block_id}",
        json=_protected_block_payload(
            start_at=T0 + timedelta(hours=14),
            end_at=T0 + timedelta(hours=22),
            protected_kind="sleep",
            title="Night sleep",
        ),
        headers=headers,
    )
    assert second_write.status_code == 200
    protected_body = second_write.json()
    assert protected_body["kind"] == "protected"
    assert protected_body["goal_id"] is None
    assert protected_body["goal_action_id"] is None
    assert protected_body["protected_kind"] == "sleep"
    assert datetime.fromisoformat(protected_body["server_updated_at"]) == clock.current

    incremental = await client.get("/time-blocks", params={"since": cursor}, headers=headers)
    assert incremental.status_code == 200
    assert [b["id"] for b in incremental.json()["time_blocks"]] == [protected_block_id]
    assert datetime.fromisoformat(incremental.json()["cursor"]) == clock.current

    no_changes = await client.get(
        "/time-blocks",
        params={"since": incremental.json()["cursor"]},
        headers=headers,
    )
    assert no_changes.status_code == 200
    assert no_changes.json()["time_blocks"] == []
    assert datetime.fromisoformat(no_changes.json()["cursor"]) == clock.current


async def test_time_block_last_edit_wins_and_soft_delete_syncs(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    block_id = str(uuid4())
    t1 = T0 + timedelta(minutes=1)
    await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(goal_id, title="Current", updated_at=t1),
        headers=headers,
    )

    older = await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(goal_id, title="Stale", updated_at=T0),
        headers=headers,
    )
    tie = await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(goal_id, title="Tie", updated_at=t1),
        headers=headers,
    )
    assert older.status_code == 200
    assert older.json()["title"] == "Current"
    assert tie.status_code == 200
    assert tie.json()["title"] == "Current"

    clock.current = T0 + timedelta(minutes=5)
    t2 = T0 + timedelta(minutes=2)
    deleted = await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(goal_id, title="Current", updated_at=t2, deleted_at=t2),
        headers=headers,
    )
    assert deleted.status_code == 200
    assert datetime.fromisoformat(deleted.json()["deleted_at"]) == t2
    assert datetime.fromisoformat(deleted.json()["server_updated_at"]) == clock.current

    pull = await client.get("/time-blocks", headers=headers)
    assert len(pull.json()["time_blocks"]) == 1
    assert datetime.fromisoformat(pull.json()["time_blocks"][0]["deleted_at"]) == t2


async def test_time_blocks_require_authentication(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api

    listing = await client.get("/time-blocks")
    write = await client.put(f"/time-blocks/{uuid4()}", json=_protected_block_payload())

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_edit_their_own_time_blocks(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    block_id = str(uuid4())
    created = await client.put(
        f"/time-blocks/{block_id}",
        json=_protected_block_payload(title="Alice rest"),
        headers=alice,
    )
    assert created.status_code == 200

    bob_listing = await client.get("/time-blocks", headers=bob)
    bob_write = await client.put(
        f"/time-blocks/{block_id}",
        json=_protected_block_payload(title="Hijacked", updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/time-blocks", headers=alice)

    assert bob_listing.status_code == 200
    assert bob_listing.json()["time_blocks"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Time block not found"}
    assert [b["title"] for b in alice_listing.json()["time_blocks"]] == ["Alice rest"]


async def test_goal_block_requires_existing_non_deleted_goal_of_same_user(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal, _ = await _create_goal(client, alice)
    deleted_goal, _ = await _create_goal(client, alice, deleted_at=T0)
    missing_goal = str(uuid4())

    missing_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(missing_goal),
        headers=alice,
    )
    foreign_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(alice_goal),
        headers=bob,
    )
    deleted_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(deleted_goal),
        headers=alice,
    )

    assert missing_resp.status_code == 422
    assert missing_resp.json() == {"detail": "Goal not found"}
    assert foreign_resp.status_code == 422
    assert foreign_resp.json() == {"detail": "Goal not found"}
    assert deleted_resp.status_code == 422
    assert deleted_resp.json() == {"detail": "Goal not found"}
    assert (await client.get("/time-blocks", headers=alice)).json()["time_blocks"] == []
    assert (await client.get("/time-blocks", headers=bob)).json()["time_blocks"] == []

    # Syncing a soft-delete of a block after its goal was soft-deleted must succeed (S7 order).
    block_id = str(uuid4())
    created = await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(alice_goal),
        headers=alice,
    )
    assert created.status_code == 200
    t_del = T0 + timedelta(minutes=5)
    soft_del_goal = await client.put(
        f"/goals/{alice_goal}",
        json={
            "area_id": (await client.get("/areas", headers=alice)).json()["areas"][0]["id"],
            "title": "Ship Phase 2",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 10,
            "metric_unit": "tasks",
            "weekly_hours_target": 8,
            "status": "active",
            "updated_at": t_del.isoformat(),
            "deleted_at": t_del.isoformat(),
        },
        headers=alice,
    )
    assert soft_del_goal.status_code == 200

    soft_del_block = await client.put(
        f"/time-blocks/{block_id}",
        json=_goal_block_payload(alice_goal, updated_at=t_del, deleted_at=t_del),
        headers=alice,
    )
    assert soft_del_block.status_code == 200
    assert datetime.fromisoformat(soft_del_block.json()["deleted_at"]) == t_del


async def test_goal_block_action_must_belong_to_same_goal(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    goal_a, area_id = await _create_goal(client, alice, title="Goal A")
    goal_b, _ = await _create_goal(client, alice, area_id=area_id, title="Goal B")
    bob_goal, _ = await _create_goal(client, bob, title="Bob Goal")
    action_on_b = await _create_action(client, alice, goal_b, title="Action on B")
    bob_action = await _create_action(client, bob, bob_goal, title="Bob Action")

    wrong_goal_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(goal_a, goal_action_id=action_on_b),
        headers=alice,
    )
    foreign_action_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(goal_a, goal_action_id=bob_action),
        headers=alice,
    )
    missing_action_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(goal_a, goal_action_id=str(uuid4())),
        headers=alice,
    )

    assert wrong_goal_resp.status_code == 422
    assert wrong_goal_resp.json() == {"detail": "Goal action does not belong to goal"}
    assert foreign_action_resp.status_code == 422
    assert foreign_action_resp.json() == {"detail": "Goal action not found"}
    assert missing_action_resp.status_code == 422
    assert missing_action_resp.json() == {"detail": "Goal action not found"}
    assert (await client.get("/time-blocks", headers=alice)).json()["time_blocks"] == []

    valid_resp = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_goal_block_payload(goal_b, goal_action_id=action_on_b),
        headers=alice,
    )
    assert valid_resp.status_code == 200
    assert valid_resp.json()["goal_action_id"] == action_on_b
    persisted = (await client.get("/time-blocks", headers=alice)).json()["time_blocks"]
    assert len(persisted) == 1
    assert persisted[0]["goal_action_id"] == action_on_b


async def test_overlapping_blocks_on_same_user_and_date_are_rejected(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    goal_id, _ = await _create_goal(client, alice)
    first_id = str(uuid4())

    first = await client.put(
        f"/time-blocks/{first_id}",
        json=_goal_block_payload(
            goal_id,
            start_at=T0,
            end_at=T0 + timedelta(hours=1),
        ),
        headers=alice,
    )
    assert first.status_code == 200

    overlap = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_protected_block_payload(
            start_at=T0 + timedelta(minutes=30),
            end_at=T0 + timedelta(minutes=90),
            protected_kind="buffer",
            title="Conflicting buffer",
        ),
        headers=alice,
    )
    assert overlap.status_code == 409
    assert overlap.json() == {"detail": "Time block overlaps with an existing block"}

    # Persisted state still has only the first block.
    alice_blocks = (await client.get("/time-blocks", headers=alice)).json()["time_blocks"]
    assert [b["id"] for b in alice_blocks] == [first_id]

    # Updating the same block must not conflict with itself.
    self_update = await client.put(
        f"/time-blocks/{first_id}",
        json=_goal_block_payload(
            goal_id,
            start_at=T0,
            end_at=T0 + timedelta(hours=1),
            title="Renamed block",
            updated_at=T0 + timedelta(minutes=1),
        ),
        headers=alice,
    )
    assert self_update.status_code == 200
    assert self_update.json()["title"] == "Renamed block"

    # Adjacent back-to-back block (10:00–11:00) is allowed.
    adjacent = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_protected_block_payload(
            start_at=T0 + timedelta(hours=1),
            end_at=T0 + timedelta(hours=2),
            protected_kind="rest",
            title="Adjacent rest",
        ),
        headers=alice,
    )
    assert adjacent.status_code == 200

    # Another user can use the exact same time slot on the same date.
    bob_same_slot = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_protected_block_payload(
            start_at=T0,
            end_at=T0 + timedelta(hours=1),
            protected_kind="rest",
            title="Bob slot",
        ),
        headers=bob,
    )
    assert bob_same_slot.status_code == 200

    # Soft-deleting the first block frees its slot for a new block.
    t_del = T0 + timedelta(minutes=2)
    deleted = await client.put(
        f"/time-blocks/{first_id}",
        json=_goal_block_payload(
            goal_id,
            start_at=T0,
            end_at=T0 + timedelta(hours=1),
            updated_at=t_del,
            deleted_at=t_del,
        ),
        headers=alice,
    )
    assert deleted.status_code == 200

    replacement = await client.put(
        f"/time-blocks/{uuid4()}",
        json=_protected_block_payload(
            start_at=T0,
            end_at=T0 + timedelta(hours=1),
            protected_kind="buffer",
            title="Reused slot",
        ),
        headers=alice,
    )
    assert replacement.status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"end_at": T0.isoformat()},
        {"end_at": (T0 - timedelta(minutes=15)).isoformat()},
        {"kind": "goal", "goal_id": None, "protected_kind": None},
        {"kind": "goal", "protected_kind": "rest"},
        {"kind": "protected", "goal_id": None, "goal_action_id": None, "protected_kind": None},
        {"kind": "protected", "protected_kind": "rest"},
        {
            "kind": "protected",
            "goal_id": None,
            "goal_action_id": str(uuid4()),
            "protected_kind": "rest",
        },
        {"title": "   "},
        {"title": "x" * 201},
        {"kind": "meeting"},
        {"kind": "protected", "goal_id": None, "protected_kind": "nap"},
        {"start_at": "2026-11-28T09:00:00"},
        {"end_at": "2026-11-28T10:00:00"},
        {"updated_at": "2026-11-28T09:00:00"},
    ],
)
async def test_invalid_time_block_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock],
    overrides: dict[str, Any],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    payload = _goal_block_payload(goal_id) | overrides

    response = await client.put(f"/time-blocks/{uuid4()}", json=payload, headers=headers)

    assert response.status_code == 422
    assert (await client.get("/time-blocks", headers=headers)).json()["time_blocks"] == []


async def test_goals_sync_regression(api: tuple[AsyncClient, FakeClock]) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())

    created = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Finish Phase 2",
            "why": "Daily execution",
            "target_date": "2027-01-01",
            "metric_current": 1,
            "metric_target": 6,
            "metric_unit": "tasks",
            "weekly_hours_target": 10,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert created.status_code == 200
    assert created.json()["id"] == goal_id
    assert created.json()["title"] == "Finish Phase 2"
    assert datetime.fromisoformat(created.json()["server_updated_at"]) == T0

    first_pull = await client.get("/goals", headers=headers)
    assert first_pull.status_code == 200
    assert [g["id"] for g in first_pull.json()["goals"]] == [goal_id]
    cursor = first_pull.json()["cursor"]

    # Older edit is ignored.
    stale = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Stale title",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 6,
            "metric_unit": "tasks",
            "weekly_hours_target": 10,
            "status": "active",
            "updated_at": (T0 - timedelta(minutes=1)).isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert stale.status_code == 200
    assert stale.json()["title"] == "Finish Phase 2"

    # Newer edit wins and advances pull cursor.
    clock.current = T0 + timedelta(minutes=5)
    updated = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Finish Phase 2 API",
            "why": "Daily execution",
            "target_date": "2027-01-01",
            "metric_current": 2,
            "metric_target": 6,
            "metric_unit": "tasks",
            "weekly_hours_target": 10,
            "status": "active",
            "updated_at": (T0 + timedelta(minutes=2)).isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Finish Phase 2 API"

    second_pull = await client.get("/goals", params={"since": cursor}, headers=headers)
    assert second_pull.status_code == 200
    assert [g["title"] for g in second_pull.json()["goals"]] == ["Finish Phase 2 API"]
    assert datetime.fromisoformat(second_pull.json()["cursor"]) == clock.current
