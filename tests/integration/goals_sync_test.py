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
            await conn.execute(text("TRUNCATE TABLE goals, areas, refresh_tokens, users CASCADE"))
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE goals, areas, refresh_tokens, users CASCADE"))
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


async def _create_area(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    name: str = "Carrera",
) -> str:
    area_id = str(uuid4())
    response = await client.put(
        f"/areas/{area_id}",
        json={
            "name": name,
            "color": "#E07A5F",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert response.status_code == 200
    return area_id


def _payload(
    area_id: str,
    *,
    title: str = "Conseguir trabajo",
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "area_id": area_id,
        "title": title,
        "why": "Crecimiento profesional",
        "target_date": "2027-03-01",
        "metric_current": 3,
        "metric_target": 10,
        "metric_unit": "entrevistas",
        "weekly_hours_target": 8.5,
        "status": "active",
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def test_put_creates_a_goal_with_the_client_id(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())

    response = await client.put(f"/goals/{goal_id}", json=_payload(area_id), headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == goal_id
    assert body["area_id"] == area_id
    assert body["title"] == "Conseguir trabajo"
    assert body["why"] == "Crecimiento profesional"
    assert body["target_date"] == "2027-03-01"
    assert body["metric_current"] == 3.0
    assert body["metric_target"] == 10.0
    assert body["metric_unit"] == "entrevistas"
    assert body["weekly_hours_target"] == 8.5
    assert body["status"] == "active"
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0


async def test_put_allows_null_optional_fields(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())

    response = await client.put(
        f"/goals/{goal_id}",
        json=_payload(area_id, why=None, target_date=None),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["why"] is None
    assert body["target_date"] is None


async def test_put_and_get_accept_and_return_null_metric_fields(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())

    response = await client.put(
        f"/goals/{goal_id}",
        json=_payload(
            area_id,
            title="Conseguir un segundo trabajo",
            metric_current=None,
            metric_target=None,
            metric_unit=None,
        ),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["metric_current"] is None
    assert body["metric_target"] is None
    assert body["metric_unit"] is None

    listing = await client.get("/goals", headers=headers)
    assert listing.status_code == 200
    pulled = listing.json()["goals"]
    assert len(pulled) == 1
    assert pulled[0]["id"] == goal_id
    assert pulled[0]["metric_current"] is None
    assert pulled[0]["metric_target"] is None
    assert pulled[0]["metric_unit"] is None


async def test_put_accepts_omitted_metric_fields_as_null(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())
    payload = _payload(area_id, title="Sin métrica")
    del payload["metric_current"]
    del payload["metric_target"]
    del payload["metric_unit"]

    response = await client.put(f"/goals/{goal_id}", json=payload, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["metric_current"] is None
    assert body["metric_target"] is None
    assert body["metric_unit"] is None


async def test_put_rejects_invalid_non_null_metric_fields_even_when_optional(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)

    bad_target = await client.put(
        f"/goals/{uuid4()}",
        json=_payload(area_id, metric_current=None, metric_target=0, metric_unit=None),
        headers=headers,
    )
    assert bad_target.status_code == 422

    bad_unit = await client.put(
        f"/goals/{uuid4()}",
        json=_payload(area_id, metric_current=None, metric_target=None, metric_unit="   "),
        headers=headers,
    )
    assert bad_unit.status_code == 422


async def test_newer_edit_replaces_the_stored_goal(api: tuple[AsyncClient, FakeClock]) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())
    await client.put(f"/goals/{goal_id}", json=_payload(area_id), headers=headers)

    clock.current = T0 + timedelta(minutes=5)
    response = await client.put(
        f"/goals/{goal_id}",
        json=_payload(
            area_id,
            title="Conseguir trabajo senior",
            metric_current=10,
            status="completed",
            updated_at=T0 + timedelta(minutes=1),
        ),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Conseguir trabajo senior"
    assert body["metric_current"] == 10.0
    assert body["status"] == "completed"
    assert datetime.fromisoformat(body["server_updated_at"]) == clock.current


async def test_older_and_equal_edits_are_ignored_and_the_stored_version_returned(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())
    t1 = T0 + timedelta(minutes=1)
    await client.put(
        f"/goals/{goal_id}",
        json=_payload(area_id, title="Conseguir trabajo senior", updated_at=t1),
        headers=headers,
    )

    older = await client.put(
        f"/goals/{goal_id}",
        json=_payload(area_id, title="Vieja", updated_at=T0),
        headers=headers,
    )
    tie = await client.put(
        f"/goals/{goal_id}",
        json=_payload(area_id, title="Empate", updated_at=t1),
        headers=headers,
    )

    assert older.status_code == 200
    assert older.json()["title"] == "Conseguir trabajo senior"
    assert tie.status_code == 200
    assert tie.json()["title"] == "Conseguir trabajo senior"
    listing = await client.get("/goals", headers=headers)
    assert [g["title"] for g in listing.json()["goals"]] == ["Conseguir trabajo senior"]


async def test_soft_delete_is_kept_and_appears_in_pull(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    goal_id = str(uuid4())
    await client.put(f"/goals/{goal_id}", json=_payload(area_id), headers=headers)
    deleted_at = T0 + timedelta(minutes=2)

    response = await client.put(
        f"/goals/{goal_id}",
        json=_payload(area_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at
    listing = await client.get("/goals", headers=headers)
    assert listing.json()["goals"][0]["deleted_at"] is not None


async def test_pull_returns_only_changes_since_the_cursor(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)
    await client.put(
        f"/goals/{uuid4()}",
        json=_payload(area_id, title="Conseguir trabajo"),
        headers=headers,
    )
    first = await client.get("/goals", headers=headers)
    cursor = first.json()["cursor"]

    clock.current = T0 + timedelta(minutes=10)
    await client.put(
        f"/goals/{uuid4()}",
        json=_payload(area_id, title="Correr 10k"),
        headers=headers,
    )
    second = await client.get("/goals", params={"since": cursor}, headers=headers)

    assert [g["title"] for g in first.json()["goals"]] == ["Conseguir trabajo"]
    assert [g["title"] for g in second.json()["goals"]] == ["Correr 10k"]
    assert datetime.fromisoformat(second.json()["cursor"]) == clock.current


async def test_pull_without_changes_keeps_the_cursor(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)

    response = await client.get("/goals", params={"since": T0.isoformat()}, headers=headers)

    assert response.status_code == 200
    assert response.json()["goals"] == []
    assert datetime.fromisoformat(response.json()["cursor"]) == T0


async def test_goals_require_authentication(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api

    listing = await client.get("/goals")
    write = await client.put(f"/goals/{uuid4()}", json=_payload(str(uuid4())))

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_edit_their_own_goals(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_area = await _create_area(client, alice)
    bob_area = await _create_area(client, bob)
    goal_id = str(uuid4())
    await client.put(f"/goals/{goal_id}", json=_payload(alice_area), headers=alice)

    bob_listing = await client.get("/goals", headers=bob)
    bob_write = await client.put(
        f"/goals/{goal_id}",
        json=_payload(bob_area, title="Hijacked", updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/goals", headers=alice)

    assert bob_listing.json()["goals"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Goal not found"}
    assert [g["title"] for g in alice_listing.json()["goals"]] == ["Conseguir trabajo"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "   "),
        ("title", "x" * 201),
        ("metric_current", -0.1),
        ("metric_target", 0),
        ("metric_target", -1),
        ("metric_unit", "   "),
        ("metric_unit", "x" * 61),
        ("weekly_hours_target", -1),
        ("status", "paused"),
        ("target_date", "not-a-date"),
        ("updated_at", "2026-11-25T12:00:00"),
    ],
)
async def test_invalid_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock], field: str, value: object
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = await _create_area(client, headers)

    payload = _payload(area_id)
    payload[field] = value

    response = await client.put(
        f"/goals/{uuid4()}",
        json=payload,
        headers=headers,
    )

    assert response.status_code == 422
    listing = await client.get("/goals", headers=headers)
    assert listing.json()["goals"] == []


async def test_area_belonging_to_another_user_or_missing_is_rejected_with_422(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_area = await _create_area(client, alice)
    missing_area = str(uuid4())

    foreign_area_resp = await client.put(
        f"/goals/{uuid4()}",
        json=_payload(alice_area),
        headers=bob,
    )
    missing_area_resp = await client.put(
        f"/goals/{uuid4()}",
        json=_payload(missing_area),
        headers=bob,
    )

    assert foreign_area_resp.status_code == 422
    assert missing_area_resp.status_code == 422
    bob_listing = await client.get("/goals", headers=bob)
    assert bob_listing.json()["goals"] == []


async def test_areas_endpoints_remain_unchanged(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = str(uuid4())
    created = await client.put(
        f"/areas/{area_id}",
        json={
            "name": "Salud",
            "color": "#E07A5F",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    listing = await client.get("/areas", headers=headers)

    assert created.status_code == 200
    assert created.json() == {
        "id": area_id,
        "name": "Salud",
        "color": "#E07A5F",
        "position": 0,
        "updated_at": created.json()["updated_at"],
        "deleted_at": None,
        "server_updated_at": created.json()["server_updated_at"],
    }
    assert listing.status_code == 200
    assert len(listing.json()["areas"]) == 1
    assert datetime.fromisoformat(listing.json()["cursor"]) == clock.current
