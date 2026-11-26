import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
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
T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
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
                text("TRUNCATE TABLE goal_actions, goals, areas, refresh_tokens, users CASCADE")
            )
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("TRUNCATE TABLE goal_actions, goals, areas, refresh_tokens, users CASCADE")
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
            "name": "Carrera",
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
    deleted_at: datetime | None = None,
) -> tuple[str, str]:
    resolved_area_id = area_id or await _create_area(client, headers)
    goal_id = str(uuid4())
    response = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": resolved_area_id,
            "title": "Conseguir trabajo",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 10,
            "metric_unit": "entrevistas",
            "weekly_hours_target": 8,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": deleted_at.isoformat() if deleted_at else None,
        },
        headers=headers,
    )
    assert response.status_code == 200
    return goal_id, resolved_area_id


def _payload(
    goal_id: str,
    *,
    title: str = "Actualizar CV",
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "goal_id": goal_id,
        "title": title,
        "kind": "task",
        "done": False,
        "position": 0,
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def test_put_creates_a_goal_action_with_the_client_id(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = str(uuid4())

    response = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(goal_id, kind="milestone", position=2),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == action_id
    assert body["goal_id"] == goal_id
    assert body["title"] == "Actualizar CV"
    assert body["kind"] == "milestone"
    assert body["done"] is False
    assert body["position"] == 2
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0


async def test_put_defaults_done_to_false_when_omitted(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = str(uuid4())
    payload = _payload(goal_id)
    del payload["done"]

    response = await client.put(f"/goal-actions/{action_id}", json=payload, headers=headers)

    assert response.status_code == 200
    assert response.json()["done"] is False


async def test_newer_edit_replaces_the_stored_goal_action(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = str(uuid4())
    await client.put(f"/goal-actions/{action_id}", json=_payload(goal_id), headers=headers)

    clock.current = T0 + timedelta(minutes=5)
    response = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(
            goal_id,
            title="Enviar CV actualizado",
            kind="milestone",
            done=True,
            position=1,
            updated_at=T0 + timedelta(minutes=1),
        ),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Enviar CV actualizado"
    assert body["kind"] == "milestone"
    assert body["done"] is True
    assert body["position"] == 1
    assert datetime.fromisoformat(body["server_updated_at"]) == clock.current


async def test_older_and_equal_edits_are_ignored_and_the_stored_version_returned(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = str(uuid4())
    t1 = T0 + timedelta(minutes=1)
    await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(goal_id, title="Enviar CV", updated_at=t1),
        headers=headers,
    )

    older = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(goal_id, title="Vieja", updated_at=T0),
        headers=headers,
    )
    tie = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(goal_id, title="Empate", updated_at=t1),
        headers=headers,
    )

    assert older.status_code == 200
    assert older.json()["title"] == "Enviar CV"
    assert tie.status_code == 200
    assert tie.json()["title"] == "Enviar CV"
    listing = await client.get("/goal-actions", headers=headers)
    assert [a["title"] for a in listing.json()["goal_actions"]] == ["Enviar CV"]


async def test_soft_delete_is_kept_and_appears_in_pull(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    action_id = str(uuid4())
    await client.put(f"/goal-actions/{action_id}", json=_payload(goal_id), headers=headers)
    deleted_at = T0 + timedelta(minutes=2)

    response = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(goal_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at
    listing = await client.get("/goal-actions", headers=headers)
    assert listing.json()["goal_actions"][0]["deleted_at"] is not None


async def test_pull_returns_only_changes_since_the_cursor(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    await client.put(
        f"/goal-actions/{uuid4()}",
        json=_payload(goal_id, title="Actualizar CV"),
        headers=headers,
    )
    first = await client.get("/goal-actions", headers=headers)
    cursor = first.json()["cursor"]

    clock.current = T0 + timedelta(minutes=10)
    await client.put(
        f"/goal-actions/{uuid4()}",
        json=_payload(goal_id, title="Postular a 5 vacantes"),
        headers=headers,
    )
    second = await client.get("/goal-actions", params={"since": cursor}, headers=headers)

    assert [a["title"] for a in first.json()["goal_actions"]] == ["Actualizar CV"]
    assert [a["title"] for a in second.json()["goal_actions"]] == ["Postular a 5 vacantes"]
    assert datetime.fromisoformat(second.json()["cursor"]) == clock.current


async def test_pull_without_changes_keeps_the_cursor(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)

    response = await client.get("/goal-actions", params={"since": T0.isoformat()}, headers=headers)

    assert response.status_code == 200
    assert response.json()["goal_actions"] == []
    assert datetime.fromisoformat(response.json()["cursor"]) == T0


async def test_goal_actions_require_authentication(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api

    listing = await client.get("/goal-actions")
    write = await client.put(f"/goal-actions/{uuid4()}", json=_payload(str(uuid4())))

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_edit_their_own_goal_actions(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal, _ = await _create_goal(client, alice)
    bob_goal, _ = await _create_goal(client, bob)
    action_id = str(uuid4())
    await client.put(f"/goal-actions/{action_id}", json=_payload(alice_goal), headers=alice)

    bob_listing = await client.get("/goal-actions", headers=bob)
    bob_write = await client.put(
        f"/goal-actions/{action_id}",
        json=_payload(bob_goal, title="Hijacked", updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/goal-actions", headers=alice)

    assert bob_listing.json()["goal_actions"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Goal action not found"}
    assert [a["title"] for a in alice_listing.json()["goal_actions"]] == ["Actualizar CV"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "   "),
        ("title", "x" * 201),
        ("kind", "habit"),
        ("position", -1),
        ("updated_at", "2026-11-25T12:00:00"),
    ],
)
async def test_invalid_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock], field: str, value: object
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)

    payload = _payload(goal_id)
    payload[field] = value

    response = await client.put(
        f"/goal-actions/{uuid4()}",
        json=payload,
        headers=headers,
    )

    assert response.status_code == 422
    listing = await client.get("/goal-actions", headers=headers)
    assert listing.json()["goal_actions"] == []


async def test_goal_belonging_to_another_user_or_missing_is_rejected_with_422(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal, _ = await _create_goal(client, alice)
    missing_goal = str(uuid4())

    foreign_goal_resp = await client.put(
        f"/goal-actions/{uuid4()}",
        json=_payload(alice_goal),
        headers=bob,
    )
    missing_goal_resp = await client.put(
        f"/goal-actions/{uuid4()}",
        json=_payload(missing_goal),
        headers=bob,
    )

    assert foreign_goal_resp.status_code == 422
    assert foreign_goal_resp.json() == {"detail": "Goal not found"}
    assert missing_goal_resp.status_code == 422
    assert missing_goal_resp.json() == {"detail": "Goal not found"}
    bob_listing = await client.get("/goal-actions", headers=bob)
    assert bob_listing.json()["goal_actions"] == []


async def test_soft_deleted_goal_still_accepts_goal_action_writes(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers, deleted_at=T0)
    deleted_at = T0 + timedelta(minutes=1)

    response = await client.put(
        f"/goal-actions/{uuid4()}",
        json=_payload(goal_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["goal_id"] == goal_id
    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at


async def test_goals_endpoints_remain_unchanged(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())
    created = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Conseguir trabajo",
            "why": "Crecimiento profesional",
            "target_date": "2027-03-01",
            "metric_current": 3,
            "metric_target": 10,
            "metric_unit": "entrevistas",
            "weekly_hours_target": 8.5,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    listing = await client.get("/goals", headers=headers)

    assert created.status_code == 200
    assert created.json() == {
        "id": goal_id,
        "area_id": area_id,
        "title": "Conseguir trabajo",
        "why": "Crecimiento profesional",
        "target_date": "2027-03-01",
        "metric_current": 3.0,
        "metric_target": 10.0,
        "metric_unit": "entrevistas",
        "weekly_hours_target": 8.5,
        "status": "active",
        "updated_at": created.json()["updated_at"],
        "deleted_at": None,
        "server_updated_at": created.json()["server_updated_at"],
    }
    assert listing.status_code == 200
    assert len(listing.json()["goals"]) == 1
    assert datetime.fromisoformat(listing.json()["cursor"]) == clock.current
