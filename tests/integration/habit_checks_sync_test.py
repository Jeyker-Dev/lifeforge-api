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
T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
CHECK_DATE = date(2026, 12, 9)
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
                    "TRUNCATE TABLE habit_checks, habits, goals, areas, "
                    "refresh_tokens, users CASCADE"
                )
            )
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE habit_checks, habits, goals, areas, "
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


async def _create_habit(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    deleted_at: datetime | None = None,
) -> str:
    area_id = str(uuid4())
    area_resp = await client.put(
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
    assert area_resp.status_code == 200

    goal_id = str(uuid4())
    goal_resp = await client.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Correr 10k",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 10,
            "metric_unit": "km",
            "weekly_hours_target": 4,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert goal_resp.status_code == 200

    habit_id = str(uuid4())
    habit_resp = await client.put(
        f"/habits/{habit_id}",
        json={
            "goal_id": goal_id,
            "title": "Salir a correr",
            "frequency_per_week": 3,
            "reminder_time": "07:30",
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": deleted_at.isoformat() if deleted_at else None,
        },
        headers=headers,
    )
    assert habit_resp.status_code == 200
    return habit_id


def _payload(
    habit_id: str,
    *,
    check_date: date = CHECK_DATE,
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "habit_id": habit_id,
        "date": check_date.isoformat(),
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def _fetch_check_rows(database_url: str, habit_id: str) -> list[tuple[Any, ...]]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT id, habit_id, date, updated_at, deleted_at, server_updated_at "
                    "FROM habit_checks WHERE habit_id = :habit_id"
                ),
                {"habit_id": habit_id},
            )
            return [tuple(row) for row in result.all()]
    finally:
        await engine.dispose()


async def test_put_creates_a_habit_check_with_the_client_id(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    check_id = str(uuid4())

    response = await client.put(
        f"/habit-checks/{check_id}", json=_payload(habit_id), headers=headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == check_id
    assert body["habit_id"] == habit_id
    assert body["date"] == CHECK_DATE.isoformat()
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0

    rows = await _fetch_check_rows(db_url, habit_id)
    assert len(rows) == 1
    assert str(rows[0][0]) == check_id
    assert rows[0][2] == CHECK_DATE


async def test_newer_edit_replaces_and_can_restore_soft_deleted_check(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, db_url = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    check_id = str(uuid4())
    await client.put(f"/habit-checks/{check_id}", json=_payload(habit_id), headers=headers)

    clock.current = T0 + timedelta(minutes=2)
    deleted_at = T0 + timedelta(minutes=1)
    deleted = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )
    assert deleted.status_code == 200
    assert datetime.fromisoformat(deleted.json()["deleted_at"]) == deleted_at

    clock.current = T0 + timedelta(minutes=5)
    restored_at = T0 + timedelta(minutes=4)
    restored = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=restored_at, deleted_at=None),
        headers=headers,
    )
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None
    assert datetime.fromisoformat(restored.json()["server_updated_at"]) == clock.current

    rows = await _fetch_check_rows(db_url, habit_id)
    assert len(rows) == 1
    assert rows[0][4] is None


async def test_older_and_equal_edits_are_ignored_and_the_stored_version_returned(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    check_id = str(uuid4())
    t1 = T0 + timedelta(minutes=1)
    await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=t1, deleted_at=t1),
        headers=headers,
    )

    older = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=T0, deleted_at=None),
        headers=headers,
    )
    tie = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=t1, deleted_at=None),
        headers=headers,
    )

    assert older.status_code == 200
    assert datetime.fromisoformat(older.json()["deleted_at"]) == t1
    assert tie.status_code == 200
    assert datetime.fromisoformat(tie.json()["deleted_at"]) == t1


async def test_duplicate_check_for_same_habit_and_date_is_rejected_with_409(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    first_id = str(uuid4())
    second_id = str(uuid4())
    await client.put(f"/habit-checks/{first_id}", json=_payload(habit_id), headers=headers)

    duplicate = await client.put(
        f"/habit-checks/{second_id}",
        json=_payload(habit_id, updated_at=T0 + timedelta(minutes=1)),
        headers=headers,
    )

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Habit check already exists for this date"}
    rows = await _fetch_check_rows(db_url, habit_id)
    assert [str(r[0]) for r in rows] == [first_id]


async def test_soft_delete_is_kept_and_appears_in_pull(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    check_id = str(uuid4())
    await client.put(f"/habit-checks/{check_id}", json=_payload(habit_id), headers=headers)
    deleted_at = T0 + timedelta(minutes=2)

    response = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(habit_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    listing = await client.get("/habit-checks", headers=headers)
    assert listing.json()["habit_checks"][0]["deleted_at"] is not None


async def test_pull_returns_only_changes_since_the_cursor(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)
    first_id = str(uuid4())
    await client.put(f"/habit-checks/{first_id}", json=_payload(habit_id), headers=headers)
    first = await client.get("/habit-checks", headers=headers)
    cursor = first.json()["cursor"]

    clock.current = T0 + timedelta(minutes=10)
    second_id = str(uuid4())
    await client.put(
        f"/habit-checks/{second_id}",
        json=_payload(habit_id, check_date=CHECK_DATE + timedelta(days=1)),
        headers=headers,
    )
    second = await client.get("/habit-checks", params={"since": cursor}, headers=headers)

    assert [c["id"] for c in first.json()["habit_checks"]] == [first_id]
    assert [c["id"] for c in second.json()["habit_checks"]] == [second_id]
    assert datetime.fromisoformat(second.json()["cursor"]) == clock.current


async def test_pull_without_changes_keeps_the_cursor(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)

    response = await client.get("/habit-checks", params={"since": T0.isoformat()}, headers=headers)

    assert response.status_code == 200
    assert response.json()["habit_checks"] == []
    assert datetime.fromisoformat(response.json()["cursor"]) == T0


async def test_habit_checks_require_authentication(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api

    listing = await client.get("/habit-checks")
    write = await client.put(f"/habit-checks/{uuid4()}", json=_payload(str(uuid4())))

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_edit_their_own_habit_checks(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_habit = await _create_habit(client, alice)
    bob_habit = await _create_habit(client, bob)
    check_id = str(uuid4())
    await client.put(f"/habit-checks/{check_id}", json=_payload(alice_habit), headers=alice)

    bob_listing = await client.get("/habit-checks", headers=bob)
    bob_write = await client.put(
        f"/habit-checks/{check_id}",
        json=_payload(bob_habit, updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/habit-checks", headers=alice)

    assert bob_listing.json()["habit_checks"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Habit check not found"}
    assert [c["id"] for c in alice_listing.json()["habit_checks"]] == [check_id]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("date", "not-a-date"),
        ("date", "2026-02-30"),
        ("updated_at", "2026-12-09T10:00:00"),
    ],
)
async def test_invalid_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock, str], field: str, value: object
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers)

    payload = _payload(habit_id)
    payload[field] = value

    response = await client.put(f"/habit-checks/{uuid4()}", json=payload, headers=headers)

    assert response.status_code == 422
    listing = await client.get("/habit-checks", headers=headers)
    assert listing.json()["habit_checks"] == []


async def test_habit_belonging_to_another_user_or_missing_is_rejected_with_422(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_habit = await _create_habit(client, alice)

    foreign_habit_resp = await client.put(
        f"/habit-checks/{uuid4()}",
        json=_payload(alice_habit),
        headers=bob,
    )
    missing_habit_resp = await client.put(
        f"/habit-checks/{uuid4()}",
        json=_payload(str(uuid4())),
        headers=bob,
    )

    assert foreign_habit_resp.status_code == 422
    assert foreign_habit_resp.json() == {"detail": "Habit not found"}
    assert missing_habit_resp.status_code == 422
    assert missing_habit_resp.json() == {"detail": "Habit not found"}


async def test_soft_deleted_habit_still_accepts_check_writes(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    habit_id = await _create_habit(client, headers, deleted_at=T0)
    deleted_at = T0 + timedelta(minutes=1)

    response = await client.put(
        f"/habit-checks/{uuid4()}",
        json=_payload(habit_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["habit_id"] == habit_id
    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at
