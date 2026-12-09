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
T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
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


async def _create_goal(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    deleted_at: datetime | None = None,
) -> tuple[str, str]:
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
            "deleted_at": deleted_at.isoformat() if deleted_at else None,
        },
        headers=headers,
    )
    assert goal_resp.status_code == 200
    return goal_id, area_id


def _payload(
    goal_id: str,
    *,
    title: str = "Salir a correr",
    updated_at: datetime = T0,
    deleted_at: datetime | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "goal_id": goal_id,
        "title": title,
        "frequency_per_week": 3,
        "reminder_time": "07:30",
        "status": "active",
        "updated_at": updated_at.isoformat(),
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
    }
    body.update(overrides)
    return body


async def _fetch_habit_row(database_url: str, habit_id: str) -> tuple[Any, ...] | None:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT id, goal_id, title, frequency_per_week, reminder_time, status, "
                    "updated_at, deleted_at, server_updated_at FROM habits WHERE id = :id"
                ),
                {"id": habit_id},
            )
            row = result.one_or_none()
            return tuple(row) if row is not None else None
    finally:
        await engine.dispose()


async def test_put_creates_a_habit_with_the_client_id(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    habit_id = str(uuid4())

    response = await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, title="  Salir a correr  "),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == habit_id
    assert body["goal_id"] == goal_id
    assert body["title"] == "Salir a correr"
    assert body["frequency_per_week"] == 3
    assert body["reminder_time"] == "07:30"
    assert body["status"] == "active"
    assert datetime.fromisoformat(body["updated_at"]) == T0
    assert body["deleted_at"] is None
    assert datetime.fromisoformat(body["server_updated_at"]) == T0

    row = await _fetch_habit_row(db_url, habit_id)
    assert row is not None
    assert str(row[0]) == habit_id
    assert str(row[1]) == goal_id
    assert row[2] == "Salir a correr"
    assert row[3] == 3
    assert row[4] == "07:30"
    assert row[5] == "active"


async def test_put_allows_null_or_omitted_reminder_time_and_paused_status(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    habit_id = str(uuid4())
    payload = _payload(goal_id, status="paused")
    del payload["reminder_time"]

    response = await client.put(f"/habits/{habit_id}", json=payload, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["reminder_time"] is None
    assert body["status"] == "paused"


async def test_newer_edit_replaces_the_stored_habit(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, db_url = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    habit_id = str(uuid4())
    await client.put(f"/habits/{habit_id}", json=_payload(goal_id), headers=headers)

    clock.current = T0 + timedelta(minutes=5)
    response = await client.put(
        f"/habits/{habit_id}",
        json=_payload(
            goal_id,
            title="Correr 5k",
            frequency_per_week=5,
            reminder_time=None,
            status="paused",
            updated_at=T0 + timedelta(minutes=1),
        ),
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Correr 5k"
    assert body["frequency_per_week"] == 5
    assert body["reminder_time"] is None
    assert body["status"] == "paused"
    assert datetime.fromisoformat(body["server_updated_at"]) == clock.current

    row = await _fetch_habit_row(db_url, habit_id)
    assert row is not None
    assert row[2] == "Correr 5k"
    assert row[3] == 5
    assert row[4] is None
    assert row[5] == "paused"


async def test_older_and_equal_edits_are_ignored_and_the_stored_version_returned(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    habit_id = str(uuid4())
    t1 = T0 + timedelta(minutes=1)
    await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, title="Actual", updated_at=t1),
        headers=headers,
    )

    older = await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, title="Vieja", updated_at=T0),
        headers=headers,
    )
    tie = await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, title="Empate", updated_at=t1),
        headers=headers,
    )

    assert older.status_code == 200
    assert older.json()["title"] == "Actual"
    assert tie.status_code == 200
    assert tie.json()["title"] == "Actual"
    listing = await client.get("/habits", headers=headers)
    assert [h["title"] for h in listing.json()["habits"]] == ["Actual"]


async def test_soft_delete_is_kept_and_appears_in_pull(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, db_url = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    habit_id = str(uuid4())
    await client.put(f"/habits/{habit_id}", json=_payload(goal_id), headers=headers)
    deleted_at = T0 + timedelta(minutes=2)

    response = await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, updated_at=deleted_at, deleted_at=deleted_at),
        headers=headers,
    )

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["deleted_at"]) == deleted_at
    listing = await client.get("/habits", headers=headers)
    assert listing.json()["habits"][0]["deleted_at"] is not None
    row = await _fetch_habit_row(db_url, habit_id)
    assert row is not None
    assert row[7] == deleted_at


async def test_pull_returns_only_changes_since_the_cursor(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)
    await client.put(
        f"/habits/{uuid4()}",
        json=_payload(goal_id, title="Correr"),
        headers=headers,
    )
    first = await client.get("/habits", headers=headers)
    cursor = first.json()["cursor"]

    clock.current = T0 + timedelta(minutes=10)
    await client.put(
        f"/habits/{uuid4()}",
        json=_payload(goal_id, title="Estirar"),
        headers=headers,
    )
    second = await client.get("/habits", params={"since": cursor}, headers=headers)

    assert [h["title"] for h in first.json()["habits"]] == ["Correr"]
    assert [h["title"] for h in second.json()["habits"]] == ["Estirar"]
    assert datetime.fromisoformat(second.json()["cursor"]) == clock.current


async def test_pull_without_changes_keeps_the_cursor(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    headers = await _auth(client)

    response = await client.get("/habits", params={"since": T0.isoformat()}, headers=headers)

    assert response.status_code == 200
    assert response.json()["habits"] == []
    assert datetime.fromisoformat(response.json()["cursor"]) == T0


async def test_habits_require_authentication(api: tuple[AsyncClient, FakeClock, str]) -> None:
    client, _, _ = api

    listing = await client.get("/habits")
    write = await client.put(f"/habits/{uuid4()}", json=_payload(str(uuid4())))

    assert listing.status_code == 401
    assert write.status_code == 401


async def test_users_only_see_and_edit_their_own_habits(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal, _ = await _create_goal(client, alice)
    bob_goal, _ = await _create_goal(client, bob)
    habit_id = str(uuid4())
    await client.put(f"/habits/{habit_id}", json=_payload(alice_goal), headers=alice)

    bob_listing = await client.get("/habits", headers=bob)
    bob_write = await client.put(
        f"/habits/{habit_id}",
        json=_payload(bob_goal, title="Hijacked", updated_at=T0 + timedelta(days=1)),
        headers=bob,
    )
    alice_listing = await client.get("/habits", headers=alice)

    assert bob_listing.json()["habits"] == []
    assert bob_write.status_code == 404
    assert bob_write.json() == {"detail": "Habit not found"}
    assert [h["title"] for h in alice_listing.json()["habits"]] == ["Salir a correr"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "   "),
        ("title", "x" * 201),
        ("frequency_per_week", 0),
        ("frequency_per_week", 8),
        ("reminder_time", "8:30"),
        ("reminder_time", "24:00"),
        ("reminder_time", "12:60"),
        ("reminder_time", "07:30:00"),
        ("status", "completed"),
        ("updated_at", "2026-12-09T10:00:00"),
    ],
)
async def test_invalid_payload_is_rejected_without_writing(
    api: tuple[AsyncClient, FakeClock, str], field: str, value: object
) -> None:
    client, _, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers)

    payload = _payload(goal_id)
    payload[field] = value

    response = await client.put(f"/habits/{uuid4()}", json=payload, headers=headers)

    assert response.status_code == 422
    listing = await client.get("/habits", headers=headers)
    assert listing.json()["habits"] == []


async def test_goal_belonging_to_another_user_or_missing_is_rejected_with_422(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, _, _ = api
    alice = await _auth(client, "alice@example.com")
    bob = await _auth(client, "bob@example.com")
    alice_goal, _ = await _create_goal(client, alice)
    missing_goal = str(uuid4())

    foreign_goal_resp = await client.put(
        f"/habits/{uuid4()}",
        json=_payload(alice_goal),
        headers=bob,
    )
    missing_goal_resp = await client.put(
        f"/habits/{uuid4()}",
        json=_payload(missing_goal),
        headers=bob,
    )

    assert foreign_goal_resp.status_code == 422
    assert foreign_goal_resp.json() == {"detail": "Goal not found"}
    assert missing_goal_resp.status_code == 422
    assert missing_goal_resp.json() == {"detail": "Goal not found"}
    bob_listing = await client.get("/habits", headers=bob)
    assert bob_listing.json()["habits"] == []


async def test_soft_deleting_goal_does_not_delete_its_habits_and_preserves_data(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, db_url = api
    headers = await _auth(client)
    goal_id, area_id = await _create_goal(client, headers)
    habit_id = str(uuid4())
    await client.put(
        f"/habits/{habit_id}",
        json=_payload(
            goal_id,
            title="Meditar 10 minutos",
            frequency_per_week=5,
            reminder_time="08:00",
            status="active",
        ),
        headers=headers,
    )
    check_id = str(uuid4())
    check_resp = await client.put(
        f"/habit-checks/{check_id}",
        json={
            "habit_id": habit_id,
            "date": "2026-12-09",
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    assert check_resp.status_code == 200

    deleted_at = T0 + timedelta(minutes=3)
    clock.current = deleted_at
    goal_delete = await client.put(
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
            "updated_at": deleted_at.isoformat(),
            "deleted_at": deleted_at.isoformat(),
        },
        headers=headers,
    )
    assert goal_delete.status_code == 200
    assert datetime.fromisoformat(goal_delete.json()["deleted_at"]) == deleted_at

    habits_pull = await client.get("/habits", headers=headers)
    assert habits_pull.status_code == 200
    habits = habits_pull.json()["habits"]
    assert len(habits) == 1
    assert habits[0]["id"] == habit_id
    assert habits[0]["goal_id"] == goal_id
    assert habits[0]["title"] == "Meditar 10 minutos"
    assert habits[0]["frequency_per_week"] == 5
    assert habits[0]["reminder_time"] == "08:00"
    assert habits[0]["status"] == "active"
    assert habits[0]["deleted_at"] is None

    checks_pull = await client.get("/habit-checks", headers=headers)
    assert checks_pull.status_code == 200
    assert [c["id"] for c in checks_pull.json()["habit_checks"]] == [check_id]
    assert checks_pull.json()["habit_checks"][0]["deleted_at"] is None

    row = await _fetch_habit_row(db_url, habit_id)
    assert row is not None
    assert row[7] is None


async def test_soft_deleted_goal_still_accepts_habit_updates(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    goal_id, _ = await _create_goal(client, headers, deleted_at=T0)
    habit_id = str(uuid4())
    clock.current = T0 + timedelta(minutes=1)

    response = await client.put(
        f"/habits/{habit_id}",
        json=_payload(goal_id, title="Hábito en meta borrada", updated_at=clock.current),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["goal_id"] == goal_id
    assert response.json()["title"] == "Hábito en meta borrada"
    assert response.json()["deleted_at"] is None


async def test_goals_endpoints_remain_unchanged(
    api: tuple[AsyncClient, FakeClock, str],
) -> None:
    client, clock, _ = api
    headers = await _auth(client)
    goal_id, area_id = await _create_goal(client, headers)

    listing = await client.get("/goals", headers=headers)

    assert listing.status_code == 200
    assert len(listing.json()["goals"]) == 1
    goal = listing.json()["goals"][0]
    assert goal["id"] == goal_id
    assert goal["area_id"] == area_id
    assert datetime.fromisoformat(listing.json()["cursor"]) == clock.current
