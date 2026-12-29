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
T0 = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)
WEEK = date(2026, 12, 21)
PASSWORD = "correct-horse-12"
TRUNCATE = "TRUNCATE TABLE weekly_reviews, areas, refresh_tokens, users CASCADE"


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
            await conn.execute(text(TRUNCATE))
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(TRUNCATE))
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
async def api(migrated_db_url: str) -> AsyncIterator[tuple[AsyncClient, FakeClock, str]]:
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
        yield client, clock, migrated_db_url


async def _auth(client: AsyncClient, email: str = "alice@example.com") -> dict[str, str]:
    response = await client.post("/auth/token", data={"username": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _payload(
    *,
    week: date = WEEK,
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "week_start": week.isoformat(),
        "neglected_areas": [{"area_id": str(uuid4()), "reason": "no_time"}],
        "lesson": "Agendar llamadas familiares antes de cenar",
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def _row_count(database_url: str) -> int:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT count(*) FROM weekly_reviews"))
            return int(result.scalar_one())
    finally:
        await engine.dispose()


async def test_put_creates_a_review_with_reasons_and_lesson(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    review_id = str(uuid4())
    area_id = str(uuid4())
    body = _payload(neglected_areas=[{"area_id": area_id, "reason": "forgot"}])

    response = await client.put(f"/weekly-reviews/{review_id}", json=body, headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == review_id
    assert data["week_start"] == WEEK.isoformat()
    assert data["neglected_areas"] == [{"area_id": area_id, "reason": "forgot"}]
    assert data["lesson"] == body["lesson"]
    assert data["deleted_at"] is None
    assert datetime.fromisoformat(data["server_updated_at"]) == T0
    assert await _row_count(db_url) == 1


async def test_get_lists_changes_with_cursor_and_soft_deleted_reviews(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    first, second = str(uuid4()), str(uuid4())
    await client.put(f"/weekly-reviews/{first}", json=_payload(), headers=headers)
    clock.current = T0 + timedelta(minutes=1)
    await client.put(
        f"/weekly-reviews/{second}", json=_payload(week=date(2026, 12, 14)), headers=headers
    )

    page = (await client.get("/weekly-reviews", headers=headers)).json()
    assert [r["id"] for r in page["weekly_reviews"]] == [first, second]
    cursor = page["cursor"]
    assert datetime.fromisoformat(cursor) == clock.current

    clock.current = T0 + timedelta(minutes=2)
    deleted_at = T0 + timedelta(minutes=1, seconds=30)
    deleted = await client.put(
        f"/weekly-reviews/{first}",
        json=_payload(updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )
    assert deleted.status_code == 200

    delta = (await client.get("/weekly-reviews", params={"since": cursor}, headers=headers)).json()
    assert [r["id"] for r in delta["weekly_reviews"]] == [first]
    assert datetime.fromisoformat(delta["weekly_reviews"][0]["deleted_at"]) == deleted_at
    assert datetime.fromisoformat(delta["cursor"]) == clock.current

    empty = (
        await client.get("/weekly-reviews", params={"since": delta["cursor"]}, headers=headers)
    ).json()
    assert empty["weekly_reviews"] == []
    assert datetime.fromisoformat(empty["cursor"]) == clock.current


async def test_older_edit_is_ignored_and_stored_version_returned(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    review_id = str(uuid4())
    await client.put(
        f"/weekly-reviews/{review_id}", json=_payload(lesson="original"), headers=headers
    )

    clock.current = T0 + timedelta(minutes=5)
    response = await client.put(
        f"/weekly-reviews/{review_id}",
        json=_payload(lesson="stale", updated_at=T0 - timedelta(minutes=1)),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["lesson"] == "original"
    assert datetime.fromisoformat(response.json()["server_updated_at"]) == T0


async def test_reviews_are_isolated_per_user(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    alice = await _auth(client)
    bob = await _auth(client, "bob@example.com")
    review_id = str(uuid4())
    await client.put(f"/weekly-reviews/{review_id}", json=_payload(), headers=alice)

    bob_list = (await client.get("/weekly-reviews", headers=bob)).json()
    hijack = await client.put(
        f"/weekly-reviews/{review_id}",
        json=_payload(lesson="hijacked", updated_at=T0 + timedelta(hours=1)),
        headers=bob,
    )
    own_week = await client.put(f"/weekly-reviews/{uuid4()}", json=_payload(), headers=bob)
    alice_list = (await client.get("/weekly-reviews", headers=alice)).json()

    assert bob_list["weekly_reviews"] == []
    assert hijack.status_code == 404
    assert own_week.status_code == 200  # same week, different user: no conflict
    assert [r["lesson"] for r in alice_list["weekly_reviews"]] == [
        "Agendar llamadas familiares antes de cenar"
    ]


async def test_second_review_for_the_same_week_is_a_conflict(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    await client.put(f"/weekly-reviews/{uuid4()}", json=_payload(), headers=headers)

    response = await client.put(f"/weekly-reviews/{uuid4()}", json=_payload(), headers=headers)

    assert response.status_code == 409
    assert response.json() == {"detail": "Weekly review already exists for this week"}
    assert await _row_count(db_url) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"neglected_areas": [{"area_id": str(uuid4()), "reason": "bored"}]},
        {"lesson": "x" * 2001},
        {"week_start": "not-a-date"},
        {"week_start": "2026-12-22"},
        {
            "neglected_areas": [
                {"area_id": "00000000-0000-0000-0000-000000000001", "reason": "other"},
                {"area_id": "00000000-0000-0000-0000-000000000001", "reason": "forgot"},
            ]
        },
    ],
)
async def test_invalid_payloads_are_rejected(
    api: tuple[AsyncClient, FakeClock, str], overrides: dict[str, Any]
) -> None:
    client, _, db_url = api
    headers = await _auth(client)

    response = await client.put(
        f"/weekly-reviews/{uuid4()}", json=_payload(**overrides), headers=headers
    )

    assert response.status_code == 422
    assert await _row_count(db_url) == 0


async def test_endpoints_require_authentication(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api

    assert (await client.get("/weekly-reviews")).status_code == 401
    assert (await client.put(f"/weekly-reviews/{uuid4()}", json=_payload())).status_code == 401
