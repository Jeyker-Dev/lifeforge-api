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
T0 = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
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
            await conn.execute(text("TRUNCATE TABLE areas, refresh_tokens, users CASCADE"))
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE areas, refresh_tokens, users CASCADE"))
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


def _payload(
    *,
    name: str = "Salud",
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "color": "#E07A5F",
        "position": 0,
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }


async def test_put_creates_an_area_with_the_client_id(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = str(uuid4())

    response = await client.put(f"/areas/{area_id}", json=_payload(), headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == area_id
    assert body["name"] == "Salud"
    assert body["color"] == "#E07A5F"
    assert body["position"] == 0
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0


async def test_newer_edit_replaces_the_stored_area(api: tuple[AsyncClient, FakeClock]) -> None:
    client, clock = api
    headers = await _auth(client)
    area_id = str(uuid4())
    await client.put(f"/areas/{area_id}", json=_payload(), headers=headers)

    clock.current = T0 + timedelta(minutes=5)
    response = await client.put(
        f"/areas/{area_id}",
        json=_payload(name="Salud física", updated_at=T0 + timedelta(minutes=1)),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Salud física"
    assert datetime.fromisoformat(response.json()["server_updated_at"]) == clock.current


async def test_older_edit_is_ignored_and_the_stored_version_returned(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = str(uuid4())
    await client.put(
        f"/areas/{area_id}",
        json=_payload(name="Salud física", updated_at=T0 + timedelta(minutes=1)),
        headers=headers,
    )

    response = await client.put(
        f"/areas/{area_id}", json=_payload(name="Vieja", updated_at=T0), headers=headers
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Salud física"
    listing = await client.get("/areas", headers=headers)
    assert [a["name"] for a in listing.json()["areas"]] == ["Salud física"]


async def test_soft_delete_is_kept_and_synced(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api
    headers = await _auth(client)
    area_id = str(uuid4())
    await client.put(f"/areas/{area_id}", json=_payload(), headers=headers)
    deleted_at = T0 + timedelta(minutes=2)

    response = await client.put(
        f"/areas/{area_id}",
        json=_payload(updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at
    listing = await client.get("/areas", headers=headers)
    assert listing.json()["areas"][0]["deleted_at"] is not None


async def test_pull_returns_only_changes_since_the_cursor(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, clock = api
    headers = await _auth(client)
    await client.put(f"/areas/{uuid4()}", json=_payload(name="Salud"), headers=headers)
    first = await client.get("/areas", headers=headers)
    cursor = first.json()["cursor"]

    clock.current = T0 + timedelta(minutes=10)
    await client.put(f"/areas/{uuid4()}", json=_payload(name="Carrera"), headers=headers)
    second = await client.get("/areas", params={"since": cursor}, headers=headers)

    assert [a["name"] for a in first.json()["areas"]] == ["Salud"]
    assert [a["name"] for a in second.json()["areas"]] == ["Carrera"]
    assert datetime.fromisoformat(second.json()["cursor"]) == clock.current


async def test_pull_without_changes_keeps_the_cursor(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api
    headers = await _auth(client)

    response = await client.get("/areas", params={"since": T0.isoformat()}, headers=headers)

    assert response.status_code == 200
    assert response.json()["areas"] == []
    assert datetime.fromisoformat(response.json()["cursor"]) == T0


async def test_users_only_see_and_edit_their_own_areas(
    api: tuple[AsyncClient, FakeClock],
) -> None:
    client, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    area_id = str(uuid4())
    await client.put(f"/areas/{area_id}", json=_payload(), headers=alice)

    bob_listing = await client.get("/areas", headers=bob)
    bob_write = await client.put(
        f"/areas/{area_id}",
        json=_payload(name="Hijacked", updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/areas", headers=alice)

    assert bob_listing.json()["areas"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Area not found"}
    assert [a["name"] for a in alice_listing.json()["areas"]] == ["Salud"]


async def test_areas_require_authentication(api: tuple[AsyncClient, FakeClock]) -> None:
    client, _ = api

    listing = await client.get("/areas")
    write = await client.put(f"/areas/{uuid4()}", json=_payload())

    assert listing.status_code == 401
    assert write.status_code == 401


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "   "),
        ("name", "x" * 61),
        ("color", "red"),
        ("position", -1),
        ("updated_at", "2026-11-24T12:00:00"),
    ],
)
async def test_invalid_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock], field: str, value: object
) -> None:
    client, _ = api
    headers = await _auth(client)
    payload = _payload()
    payload[field] = value

    response = await client.put(f"/areas/{uuid4()}", json=payload, headers=headers)

    assert response.status_code == 422
    listing = await client.get("/areas", headers=headers)
    assert listing.json()["areas"] == []
