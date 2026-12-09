import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.api_tokens.repository import SqlAlchemyApiTokenRepository
from app.api_tokens.service import ApiTokenService
from app.auth.passwords import PasswordHasher
from app.config import Settings
from app.db import create_engine, create_session_factory
from app.goal_actions.repository import SqlAlchemyGoalActionRepository
from app.main import create_app
from app.time_blocks.repository import SqlAlchemyTimeBlockRepository
from app.users.repository import SqlAlchemyUserRepository

TEST_JWT_SECRET = "test-secret-key-with-at-least-32-chars"
T0 = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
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
                    "TRUNCATE TABLE api_tokens, habit_checks, habits, time_entries, time_blocks, "
                    "goal_actions, goals, areas, refresh_tokens, users CASCADE"
                )
            )
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE api_tokens, habit_checks, habits, time_entries, time_blocks, "
                    "goal_actions, goals, areas, refresh_tokens, users CASCADE"
                )
            )
        await engine.dispose()


async def _insert_user(database_url: str, email: str) -> UUID:
    user_id = uuid4()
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
                    "id": str(user_id),
                    "email": email,
                    "password_hash": PasswordHasher().hash(PASSWORD),
                    "now": T0,
                },
            )
    finally:
        await engine.dispose()
    return user_id


async def _create_api_token(
    database_url: str,
    user_id: UUID,
    clock: FakeClock,
    name: str = "Claude Code",
) -> tuple[UUID, str]:
    engine = create_engine(database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = ApiTokenService(
                tokens=SqlAlchemyApiTokenRepository(session),
                users=SqlAlchemyUserRepository(session),
                clock=clock,
            )
            created = await service.create(user_id, name)
            return created.token.id, created.plain_token
    finally:
        await engine.dispose()


async def _revoke_api_token(
    database_url: str,
    user_id: UUID,
    token_id: UUID,
    clock: FakeClock,
) -> None:
    engine = create_engine(database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = ApiTokenService(
                tokens=SqlAlchemyApiTokenRepository(session),
                users=SqlAlchemyUserRepository(session),
                clock=clock,
            )
            await service.revoke(user_id, token_id)
    finally:
        await engine.dispose()


@pytest.fixture
async def mcp_env(
    migrated_db_url: str,
) -> AsyncIterator[tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID]]:
    alice_id = await _insert_user(migrated_db_url, "alice@example.com")
    bob_id = await _insert_user(migrated_db_url, "bob@example.com")
    clock = FakeClock(T0)
    _, alice_token = await _create_api_token(migrated_db_url, alice_id, clock, "Alice MCP")
    _, bob_token = await _create_api_token(migrated_db_url, bob_id, clock, "Bob MCP")

    settings = Settings(
        _env_file=None,
        database_url=migrated_db_url,
        jwt_secret=SecretStr(TEST_JWT_SECRET),
    )
    application = create_app(settings=settings, clock=clock)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=ASGITransport(app=application), base_url="http://localhost") as http,
    ):
        yield application, http, clock, alice_token, bob_token, alice_id, bob_id


@asynccontextmanager
async def _mcp_session(
    application: FastAPI,
    token: str,
    *,
    base_url: str = "http://localhost",
) -> AsyncIterator[ClientSession]:
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=application),
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{base_url}/mcp", http_client=client) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def _jwt_headers(client: AsyncClient, email: str = "alice@example.com") -> dict[str, str]:
    response = await client.post("/auth/token", data={"username": email, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_area(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    name: str = "Salud",
    position: int = 0,
    deleted_at: datetime | None = None,
) -> str:
    area_id = str(uuid4())
    response = await client.put(
        f"/areas/{area_id}",
        json={
            "name": name,
            "color": "#81B29A",
            "position": position,
            "updated_at": T0.isoformat(),
            "deleted_at": deleted_at.isoformat() if deleted_at else None,
        },
        headers=headers,
    )
    assert response.status_code == 200
    return area_id


def _error_text(result: CallToolResult) -> str:
    assert result.is_error is True
    parts = [block.text for block in result.content if isinstance(block, TextContent)]
    return "\n".join(parts)


async def test_mcp_auth_rejects_missing_revoked_and_jwt_tokens(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
    migrated_db_url: str,
) -> None:
    application, http, clock, _, _, alice_id, _ = mcp_env
    token_id, plain_token = await _create_api_token(migrated_db_url, alice_id, clock, "Temp")
    jwt_headers = await _jwt_headers(http, "alice@example.com")

    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Accept": "application/json, text/event-stream"}

    no_token = await http.post("/mcp", json=payload, headers=headers)
    jwt_token = await http.post("/mcp", json=payload, headers={**headers, **jwt_headers})
    unknown_token = await http.post(
        "/mcp", json=payload, headers={**headers, "Authorization": "Bearer lfk_unknown"}
    )

    await _revoke_api_token(migrated_db_url, alice_id, token_id, clock)
    revoked_token = await http.post(
        "/mcp", json=payload, headers={**headers, "Authorization": f"Bearer {plain_token}"}
    )

    assert no_token.status_code == 401
    assert jwt_token.status_code == 401
    assert unknown_token.status_code == 401
    assert revoked_token.status_code == 401

    async with _mcp_session(application, mcp_env[3]) as session:
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == {
            "list_areas",
            "create_area",
            "update_area",
            "list_goals",
            "get_goal",
            "create_goal",
            "update_goal",
            "record_progress",
            "set_goal_status",
            "delete_goal",
            "add_action",
            "update_action",
            "reorder_actions",
            "delete_action",
        }
        descriptions = {tool.name: tool.description or "" for tool in tools.tools}
        for tool_name in ("create_area", "update_area"):
            for hex_color in ("#E07A5F", "#D4A373", "#81B29A", "#D98C9B", "#A88BD9"):
                assert hex_color in descriptions[tool_name]


async def test_list_areas_and_list_goals_only_return_callers_active_data(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, _, alice_token, bob_token, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    bob_http = await _jwt_headers(http, "bob@example.com")

    alice_area_1 = await _create_area(http, alice_http, name="Salud", position=1)
    alice_area_2 = await _create_area(http, alice_http, name="Carrera", position=0)
    await _create_area(http, alice_http, name="Borrada", position=2, deleted_at=T0)
    bob_area = await _create_area(http, bob_http, name="Bob Area", position=0)

    async with _mcp_session(application, alice_token) as alice_mcp:
        areas_res = await alice_mcp.call_tool("list_areas", {})
        assert areas_res.is_error is False
        assert areas_res.structured_content is not None
        assert [a["name"] for a in areas_res.structured_content["areas"]] == ["Carrera", "Salud"]

        g1 = await alice_mcp.call_tool(
            "create_goal",
            {
                "area_id": alice_area_1,
                "title": "Correr 10k",
                "metric_current": 0,
                "metric_target": 10,
                "metric_unit": "km",
                "weekly_hours_target": 3,
            },
        )
        g2 = await alice_mcp.call_tool(
            "create_goal",
            {
                "area_id": alice_area_2,
                "title": "Publicar libro",
                "metric_current": 10,
                "metric_target": 10,
                "metric_unit": "caps",
                "weekly_hours_target": 5,
            },
        )
        assert g1.structured_content is not None
        assert g2.structured_content is not None
        await alice_mcp.call_tool(
            "set_goal_status",
            {"goal_id": g2.structured_content["id"], "status": "completed"},
        )

    async with _mcp_session(application, bob_token) as bob_mcp:
        await bob_mcp.call_tool(
            "create_goal",
            {
                "area_id": bob_area,
                "title": "Meta de Bob",
                "metric_current": 0,
                "metric_target": 1,
                "metric_unit": "item",
                "weekly_hours_target": 1,
            },
        )
        bob_areas = await bob_mcp.call_tool("list_areas", {})
        bob_goals = await bob_mcp.call_tool("list_goals", {})
        assert bob_areas.structured_content is not None
        assert bob_goals.structured_content is not None
        assert [a["name"] for a in bob_areas.structured_content["areas"]] == ["Bob Area"]
        assert [g["title"] for g in bob_goals.structured_content["goals"]] == ["Meta de Bob"]

    async with _mcp_session(application, alice_token) as alice_mcp:
        all_alice = await alice_mcp.call_tool("list_goals", {})
        by_area = await alice_mcp.call_tool("list_goals", {"area_id": alice_area_1})
        by_status = await alice_mcp.call_tool("list_goals", {"status": "completed"})
        assert all_alice.structured_content is not None
        assert by_area.structured_content is not None
        assert by_status.structured_content is not None
        assert {g["title"] for g in all_alice.structured_content["goals"]} == {
            "Correr 10k",
            "Publicar libro",
        }
        assert [g["title"] for g in by_area.structured_content["goals"]] == ["Correr 10k"]
        assert [g["title"] for g in by_status.structured_content["goals"]] == ["Publicar libro"]


async def test_goal_lifecycle_partial_update_and_sync_visibility(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        clock.current = T0 + timedelta(minutes=1)
        created = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Conseguir trabajo",
                "why": "Crecer",
                "target_date": "2027-03-01",
                "metric_current": 1,
                "metric_target": 10,
                "metric_unit": "entrevistas",
                "weekly_hours_target": 8,
            },
        )
        assert created.is_error is False
        assert created.structured_content is not None
        goal_id = created.structured_content["id"]
        assert created.structured_content["status"] == "active"

        clock.current = T0 + timedelta(minutes=2)
        updated = await mcp.call_tool(
            "update_goal",
            {"goal_id": goal_id, "title": "Conseguir trabajo senior"},
        )
        assert updated.is_error is False
        assert updated.structured_content is not None
        assert updated.structured_content["title"] == "Conseguir trabajo senior"
        assert updated.structured_content["why"] == "Crecer"
        assert updated.structured_content["target_date"] == "2027-03-01"
        assert updated.structured_content["metric_target"] == 10.0
        assert updated.structured_content["metric_unit"] == "entrevistas"
        assert updated.structured_content["weekly_hours_target"] == 8.0

        clock.current = T0 + timedelta(minutes=3)
        progressed = await mcp.call_tool(
            "record_progress",
            {"goal_id": goal_id, "metric_current": 5},
        )
        assert progressed.structured_content is not None
        assert progressed.structured_content["metric_current"] == 5.0

        clock.current = T0 + timedelta(minutes=4)
        completed = await mcp.call_tool(
            "set_goal_status",
            {"goal_id": goal_id, "status": "completed"},
        )
        assert completed.structured_content is not None
        assert completed.structured_content["status"] == "completed"
        assert datetime.fromisoformat(completed.structured_content["updated_at"]) == clock.current

    pull = await http.get(
        "/goals",
        params={"since": T0.isoformat()},
        headers=alice_http,
    )
    assert pull.status_code == 200
    goals = pull.json()["goals"]
    assert len(goals) == 1
    assert goals[0]["id"] == goal_id
    assert goals[0]["title"] == "Conseguir trabajo senior"
    assert goals[0]["metric_current"] == 5.0
    assert goals[0]["status"] == "completed"
    assert datetime.fromisoformat(goals[0]["server_updated_at"]) == T0 + timedelta(minutes=4)


async def test_create_and_update_goal_without_metric_in_mcp(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        clock.current = T0 + timedelta(minutes=1)
        created = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Conseguir un segundo trabajo",
                "weekly_hours_target": 6,
            },
        )
        assert created.is_error is False
        assert created.structured_content is not None
        goal_id = created.structured_content["id"]
        assert created.structured_content["metric_current"] is None
        assert created.structured_content["metric_target"] is None
        assert created.structured_content["metric_unit"] is None

        clock.current = T0 + timedelta(minutes=2)
        updated = await mcp.call_tool(
            "update_goal",
            {"goal_id": goal_id, "title": "Conseguir segundo trabajo remoto"},
        )
        assert updated.is_error is False
        assert updated.structured_content is not None
        assert updated.structured_content["title"] == "Conseguir segundo trabajo remoto"
        assert updated.structured_content["metric_current"] is None
        assert updated.structured_content["metric_target"] is None
        assert updated.structured_content["metric_unit"] is None

        clock.current = T0 + timedelta(minutes=3)
        added_metric = await mcp.call_tool(
            "update_goal",
            {
                "goal_id": goal_id,
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "ofertas",
            },
        )
        assert added_metric.is_error is False
        assert added_metric.structured_content is not None
        assert added_metric.structured_content["metric_current"] == 0.0
        assert added_metric.structured_content["metric_target"] == 5.0
        assert added_metric.structured_content["metric_unit"] == "ofertas"

    pull = await http.get("/goals", headers=alice_http)
    assert pull.status_code == 200
    assert pull.json()["goals"][0]["metric_unit"] == "ofertas"


async def test_record_progress_rejects_goal_without_metric_in_mcp(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        clock.current = T0 + timedelta(minutes=1)
        created = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Conseguir un segundo trabajo",
                "weekly_hours_target": 6,
            },
        )
        assert created.is_error is False
        assert created.structured_content is not None
        goal_id = created.structured_content["id"]

        clock.current = T0 + timedelta(minutes=2)
        rejected = await mcp.call_tool(
            "record_progress",
            {"goal_id": goal_id, "metric_current": 1},
        )
        err = _error_text(rejected).lower()
        assert "metric" in err
        assert "traceback" not in err

        fetched = await mcp.call_tool("get_goal", {"goal_id": goal_id})
        assert fetched.is_error is False
        assert fetched.structured_content is not None
        assert fetched.structured_content["metric_current"] is None
        assert fetched.structured_content["metric_target"] is None
        assert fetched.structured_content["metric_unit"] is None

    pull = await http.get("/goals", headers=alice_http)
    assert pull.status_code == 200
    pulled = pull.json()["goals"]
    assert len(pulled) == 1
    assert pulled[0]["metric_current"] is None
    assert pulled[0]["metric_target"] is None
    assert pulled[0]["metric_unit"] is None


async def test_actions_append_partial_update_and_reorder(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        goal_res = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Aprender Rust",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "proyectos",
                "weekly_hours_target": 6,
            },
        )
        assert goal_res.structured_content is not None
        goal_id = goal_res.structured_content["id"]

        clock.current = T0 + timedelta(minutes=1)
        a1 = await mcp.call_tool(
            "add_action", {"goal_id": goal_id, "title": "Leer The Book", "kind": "task"}
        )
        a2 = await mcp.call_tool(
            "add_action", {"goal_id": goal_id, "title": "Primer CLI", "kind": "milestone"}
        )
        a3 = await mcp.call_tool(
            "add_action", {"goal_id": goal_id, "title": "Tests", "kind": "task"}
        )
        assert a1.structured_content is not None
        assert a2.structured_content is not None
        assert a3.structured_content is not None
        a1_id = a1.structured_content["id"]
        a2_id = a2.structured_content["id"]
        a3_id = a3.structured_content["id"]
        assert [
            a1.structured_content["position"],
            a2.structured_content["position"],
            a3.structured_content["position"],
        ] == [0, 1, 2]

        clock.current = T0 + timedelta(minutes=2)
        upd = await mcp.call_tool("update_action", {"action_id": a2_id, "done": True})
        assert upd.structured_content is not None
        assert upd.structured_content["done"] is True
        assert upd.structured_content["title"] == "Primer CLI"
        assert upd.structured_content["kind"] == "milestone"

        clock.current = T0 + timedelta(minutes=3)
        reordered = await mcp.call_tool(
            "reorder_actions",
            {"goal_id": goal_id, "ordered_ids": [a3_id, a1_id, a2_id]},
        )
        assert reordered.is_error is False
        assert reordered.structured_content is not None
        assert [a["id"] for a in reordered.structured_content["actions"]] == [a3_id, a1_id, a2_id]

        fetched = await mcp.call_tool("get_goal", {"goal_id": goal_id})
        assert fetched.structured_content is not None
        assert [a["id"] for a in fetched.structured_content["actions"]] == [a3_id, a1_id, a2_id]
        assert [a["position"] for a in fetched.structured_content["actions"]] == [0, 1, 2]


async def test_delete_goal_soft_deletes_its_actions_and_syncs_pull(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        goal_res = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Aprender Rust",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "proyectos",
                "weekly_hours_target": 6,
            },
        )
        assert goal_res.structured_content is not None
        goal_id = goal_res.structured_content["id"]
        a1 = await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A1", "kind": "task"})
        a2 = await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A2", "kind": "task"})
        a3 = await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A3", "kind": "task"})
        assert a1.structured_content is not None
        assert a2.structured_content is not None
        assert a3.structured_content is not None
        a1_id = a1.structured_content["id"]
        a2_id = a2.structured_content["id"]
        a3_id = a3.structured_content["id"]

        clock.current = T0 + timedelta(minutes=1)
        del_one = await mcp.call_tool("delete_action", {"action_id": a1_id})
        assert del_one.is_error is False

        clock.current = T0 + timedelta(minutes=2)
        del_goal = await mcp.call_tool("delete_goal", {"goal_id": goal_id})
        assert del_goal.is_error is False
        assert del_goal.structured_content is not None
        assert del_goal.structured_content["deleted_actions_count"] == 2

        missing = await mcp.call_tool("get_goal", {"goal_id": goal_id})
        assert "not found" in _error_text(missing).lower()

    goals_pull = await http.get("/goals", headers=alice_http)
    actions_pull = await http.get("/goal-actions", headers=alice_http)
    assert goals_pull.status_code == 200
    assert actions_pull.status_code == 200
    assert len(goals_pull.json()["goals"]) == 1
    assert goals_pull.json()["goals"][0]["deleted_at"] is not None
    pulled_actions = {a["id"]: a for a in actions_pull.json()["goal_actions"]}
    assert set(pulled_actions) == {a1_id, a2_id, a3_id}
    assert all(a["deleted_at"] is not None for a in pulled_actions.values())


async def test_delete_goal_rolls_back_when_action_soft_delete_fails(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        goal_res = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Atomic Goal",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "pasos",
                "weekly_hours_target": 4,
            },
        )
        assert goal_res.structured_content is not None
        goal_id = goal_res.structured_content["id"]
        a1 = await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A1", "kind": "task"})
        a2 = await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A2", "kind": "task"})
        assert a1.structured_content is not None
        assert a2.structured_content is not None

        async def _fail_save_many(
            _self: SqlAlchemyGoalActionRepository,
            _actions: list[Any],
        ) -> list[Any]:
            raise RuntimeError("simulated action write failure")

        clock.current = T0 + timedelta(minutes=1)
        with monkeypatch.context() as patched:
            patched.setattr(SqlAlchemyGoalActionRepository, "save_many", _fail_save_many)
            failed = await mcp.call_tool("delete_goal", {"goal_id": goal_id})

        assert failed.is_error is True
        assert "traceback" not in _error_text(failed).lower()
        assert "simulated action write failure" not in _error_text(failed)

        fetched = await mcp.call_tool("get_goal", {"goal_id": goal_id})
        assert fetched.is_error is False
        assert fetched.structured_content is not None
        assert fetched.structured_content["id"] == goal_id
        assert [a["id"] for a in fetched.structured_content["actions"]] == [
            a1.structured_content["id"],
            a2.structured_content["id"],
        ]

    goals_pull = await http.get("/goals", headers=alice_http)
    actions_pull = await http.get("/goal-actions", headers=alice_http)
    assert goals_pull.status_code == 200
    assert actions_pull.status_code == 200
    assert goals_pull.json()["goals"][0]["deleted_at"] is None
    assert all(a["deleted_at"] is None for a in actions_pull.json()["goal_actions"])


async def _put_time_block(
    http: AsyncClient,
    headers: dict[str, str],
    *,
    start_at: datetime,
    **overrides: Any,
) -> str:
    block_id = str(uuid4())
    payload: dict[str, Any] = {
        "date": start_at.date().isoformat(),
        "start_at": start_at.isoformat(),
        "end_at": (start_at + timedelta(minutes=30)).isoformat(),
        "kind": "goal",
        "goal_id": None,
        "goal_action_id": None,
        "protected_kind": None,
        "title": "Block",
        "note": None,
        "updated_at": T0.isoformat(),
        "deleted_at": None,
    }
    payload.update(overrides)
    response = await http.put(f"/time-blocks/{block_id}", json=payload, headers=headers)
    assert response.status_code == 200
    return block_id


async def _put_time_entry(
    http: AsyncClient,
    headers: dict[str, str],
    *,
    started_at: datetime,
    **overrides: Any,
) -> str:
    entry_id = str(uuid4())
    payload: dict[str, Any] = {
        "started_at": started_at.isoformat(),
        "ended_at": (started_at + timedelta(minutes=25)).isoformat(),
        "goal_id": None,
        "block_id": None,
        "updated_at": T0.isoformat(),
        "deleted_at": None,
    }
    payload.update(overrides)
    response = await http.put(f"/time-entries/{entry_id}", json=payload, headers=headers)
    assert response.status_code == 200
    return entry_id


async def test_delete_goal_soft_deletes_future_time_blocks_and_keeps_past_blocks_and_entries(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")
    delete_time = T0 + timedelta(minutes=2)

    async with _mcp_session(application, alice_token) as mcp:
        g1 = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Target Goal",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "tasks",
                "weekly_hours_target": 5,
            },
        )
        g2 = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Other Goal",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "tasks",
                "weekly_hours_target": 5,
            },
        )
        assert g1.structured_content is not None and g2.structured_content is not None
        goal_a, goal_b = g1.structured_content["id"], g2.structured_content["id"]

        past_id = await _put_time_block(
            http, alice_http, start_at=T0 - timedelta(hours=2), goal_id=goal_a
        )
        current_id = await _put_time_block(http, alice_http, start_at=delete_time, goal_id=goal_a)
        future_1_id = await _put_time_block(
            http, alice_http, start_at=T0 + timedelta(hours=2), goal_id=goal_a
        )
        future_2_id = await _put_time_block(
            http, alice_http, start_at=T0 + timedelta(hours=4), goal_id=goal_a
        )
        earlier_del = T0 + timedelta(seconds=30)
        already_deleted_id = await _put_time_block(
            http,
            alice_http,
            start_at=T0 + timedelta(hours=6),
            goal_id=goal_a,
            updated_at=earlier_del.isoformat(),
            deleted_at=earlier_del.isoformat(),
        )
        other_goal_block_id = await _put_time_block(
            http, alice_http, start_at=T0 + timedelta(hours=8), goal_id=goal_b
        )
        protected_id = await _put_time_block(
            http,
            alice_http,
            start_at=T0 + timedelta(hours=10),
            kind="protected",
            protected_kind="rest",
        )
        entry_1_id = await _put_time_entry(
            http, alice_http, started_at=T0 - timedelta(hours=2), goal_id=goal_a, block_id=past_id
        )
        entry_2_id = await _put_time_entry(
            http,
            alice_http,
            started_at=T0 - timedelta(hours=1),
            goal_id=goal_a,
            block_id=future_1_id,
        )

        cursor_before = (await http.get("/time-blocks", headers=alice_http)).json()["cursor"]
        clock.current = delete_time
        del_res = await mcp.call_tool("delete_goal", {"goal_id": goal_a})

    assert del_res.is_error is False
    assert del_res.structured_content is not None
    assert del_res.structured_content["deleted_blocks_count"] == 2

    delta_blocks = (
        await http.get("/time-blocks", params={"since": cursor_before}, headers=alice_http)
    ).json()["time_blocks"]
    assert {b["id"] for b in delta_blocks} == {future_1_id, future_2_id}
    for block in delta_blocks:
        assert datetime.fromisoformat(block["deleted_at"]) == delete_time
        assert datetime.fromisoformat(block["updated_at"]) == delete_time
        assert datetime.fromisoformat(block["server_updated_at"]) == delete_time

    all_blocks = {
        b["id"]: b
        for b in (await http.get("/time-blocks", headers=alice_http)).json()["time_blocks"]
    }
    assert all_blocks[past_id]["deleted_at"] is None
    assert all_blocks[current_id]["deleted_at"] is None
    assert datetime.fromisoformat(all_blocks[already_deleted_id]["deleted_at"]) == earlier_del
    assert all_blocks[other_goal_block_id]["deleted_at"] is None
    assert all_blocks[protected_id]["deleted_at"] is None

    all_entries = {
        e["id"]: e
        for e in (await http.get("/time-entries", headers=alice_http)).json()["time_entries"]
    }
    assert set(all_entries) == {entry_1_id, entry_2_id}
    assert all(e["deleted_at"] is None for e in all_entries.values())


async def test_delete_goal_preserves_habits_and_habit_checks(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Salud")

    async with _mcp_session(application, alice_token) as mcp:
        goal_res = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Dormir mejor",
                "weekly_hours_target": 5,
            },
        )
        assert goal_res.structured_content is not None
        goal_id = goal_res.structured_content["id"]

        habit_id = str(uuid4())
        habit_resp = await http.put(
            f"/habits/{habit_id}",
            json={
                "goal_id": goal_id,
                "title": "Apagar pantallas a las 22:00",
                "frequency_per_week": 6,
                "reminder_time": "21:45",
                "status": "active",
                "updated_at": T0.isoformat(),
                "deleted_at": None,
            },
            headers=alice_http,
        )
        assert habit_resp.status_code == 200

        check_id = str(uuid4())
        check_resp = await http.put(
            f"/habit-checks/{check_id}",
            json={
                "habit_id": habit_id,
                "date": "2026-11-26",
                "updated_at": T0.isoformat(),
                "deleted_at": None,
            },
            headers=alice_http,
        )
        assert check_resp.status_code == 200

        clock.current = T0 + timedelta(minutes=2)
        del_res = await mcp.call_tool("delete_goal", {"goal_id": goal_id})
        assert del_res.is_error is False

    goals_pull = await http.get("/goals", headers=alice_http)
    assert goals_pull.status_code == 200
    assert goals_pull.json()["goals"][0]["deleted_at"] is not None

    habits_pull = await http.get("/habits", headers=alice_http)
    assert habits_pull.status_code == 200
    habits = habits_pull.json()["habits"]
    assert len(habits) == 1
    assert habits[0]["id"] == habit_id
    assert habits[0]["title"] == "Apagar pantallas a las 22:00"
    assert habits[0]["frequency_per_week"] == 6
    assert habits[0]["reminder_time"] == "21:45"
    assert habits[0]["status"] == "active"
    assert habits[0]["deleted_at"] is None

    checks_pull = await http.get("/habit-checks", headers=alice_http)
    assert checks_pull.status_code == 200
    assert [c["id"] for c in checks_pull.json()["habit_checks"]] == [check_id]
    assert checks_pull.json()["habit_checks"][0]["deleted_at"] is None


async def test_delete_goal_rolls_back_when_time_block_soft_delete_fails(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    area_id = await _create_area(http, alice_http, name="Carrera")

    async with _mcp_session(application, alice_token) as mcp:
        goal_res = await mcp.call_tool(
            "create_goal",
            {
                "area_id": area_id,
                "title": "Atomic Blocks Goal",
                "metric_current": 0,
                "metric_target": 5,
                "metric_unit": "tasks",
                "weekly_hours_target": 4,
            },
        )
        assert goal_res.structured_content is not None
        goal_id = goal_res.structured_content["id"]
        await mcp.call_tool("add_action", {"goal_id": goal_id, "title": "A1", "kind": "task"})
        future_id = await _put_time_block(
            http, alice_http, start_at=T0 + timedelta(hours=3), goal_id=goal_id
        )

        async def _fail_save_many(
            _self: SqlAlchemyTimeBlockRepository,
            _blocks: list[Any],
        ) -> list[Any]:
            raise RuntimeError("simulated block write failure")

        clock.current = T0 + timedelta(minutes=1)
        with monkeypatch.context() as patched:
            patched.setattr(
                SqlAlchemyTimeBlockRepository, "save_many", _fail_save_many, raising=False
            )
            failed = await mcp.call_tool("delete_goal", {"goal_id": goal_id})

        assert failed.is_error is True
        assert "traceback" not in _error_text(failed).lower()
        assert "simulated block write failure" not in _error_text(failed)

    assert (await http.get("/goals", headers=alice_http)).json()["goals"][0]["deleted_at"] is None
    assert (await http.get("/goal-actions", headers=alice_http)).json()["goal_actions"][0][
        "deleted_at"
    ] is None
    blocks = (await http.get("/time-blocks", headers=alice_http)).json()["time_blocks"]
    assert [b["id"] for b in blocks] == [future_id]
    assert blocks[0]["deleted_at"] is None


async def test_foreign_ids_return_not_found_and_validation_errors_are_clean(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, _, alice_token, bob_token, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    alice_area = await _create_area(http, alice_http, name="Salud")

    async with _mcp_session(application, alice_token) as alice_mcp:
        goal_res = await alice_mcp.call_tool(
            "create_goal",
            {
                "area_id": alice_area,
                "title": "Dormir 8h",
                "metric_current": 6,
                "metric_target": 8,
                "metric_unit": "horas",
                "weekly_hours_target": 56,
            },
        )
        assert goal_res.structured_content is not None
        alice_goal = goal_res.structured_content["id"]
        action_res = await alice_mcp.call_tool(
            "add_action", {"goal_id": alice_goal, "title": "Sin pantallas", "kind": "task"}
        )
        assert action_res.structured_content is not None
        alice_action = action_res.structured_content["id"]

        bad_title = await alice_mcp.call_tool(
            "create_goal",
            {
                "area_id": alice_area,
                "title": "   ",
                "metric_current": 0,
                "metric_target": 1,
                "metric_unit": "vez",
                "weekly_hours_target": 1,
            },
        )
        assert "Traceback" not in _error_text(bad_title)

    async with _mcp_session(application, bob_token) as bob_mcp:
        r_create = await bob_mcp.call_tool(
            "create_goal",
            {
                "area_id": alice_area,
                "title": "Robar area",
                "metric_current": 0,
                "metric_target": 1,
                "metric_unit": "u",
                "weekly_hours_target": 1,
            },
        )
        r_get = await bob_mcp.call_tool("get_goal", {"goal_id": alice_goal})
        r_upd = await bob_mcp.call_tool("update_goal", {"goal_id": alice_goal, "title": "Hijacked"})
        r_prog = await bob_mcp.call_tool(
            "record_progress", {"goal_id": alice_goal, "metric_current": 1}
        )
        r_stat = await bob_mcp.call_tool(
            "set_goal_status", {"goal_id": alice_goal, "status": "completed"}
        )
        r_del = await bob_mcp.call_tool("delete_goal", {"goal_id": alice_goal})
        r_add_act = await bob_mcp.call_tool(
            "add_action", {"goal_id": alice_goal, "title": "Hack", "kind": "task"}
        )
        r_upd_act = await bob_mcp.call_tool(
            "update_action", {"action_id": alice_action, "done": True}
        )
        r_reord = await bob_mcp.call_tool(
            "reorder_actions", {"goal_id": alice_goal, "ordered_ids": [alice_action]}
        )
        r_del_act = await bob_mcp.call_tool("delete_action", {"action_id": alice_action})

        for res in (
            r_create,
            r_get,
            r_upd,
            r_prog,
            r_stat,
            r_del,
            r_add_act,
            r_upd_act,
            r_reord,
            r_del_act,
        ):
            msg = _error_text(res).lower()
            assert "not found" in msg
            assert "traceback" not in msg


async def test_disallowed_host_header_is_rejected_and_configured_host_is_accepted(
    migrated_db_url: str,
) -> None:
    user_id = await _insert_user(migrated_db_url, "alice@example.com")
    clock = FakeClock(T0)
    _, token = await _create_api_token(migrated_db_url, user_id, clock, "Host Check")
    settings = Settings(
        _env_file=None,
        database_url=migrated_db_url,
        jwt_secret=SecretStr(TEST_JWT_SECRET),
        mcp_allowed_hosts=["lifeforge-api.duckdns.org"],
    )
    application = create_app(settings=settings, clock=clock)
    async with (
        application.router.lifespan_context(application),
        AsyncClient(transport=ASGITransport(app=application), base_url="http://localhost") as http,
    ):
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

        rejected = await http.post(
            "/mcp", json=payload, headers={**headers, "Host": "evil.example"}
        )
        localhost_rejected = await http.post(
            "/mcp", json=payload, headers={**headers, "Host": "localhost"}
        )
        allowed = await http.post(
            "/mcp",
            json=payload,
            headers={**headers, "Host": "lifeforge-api.duckdns.org"},
        )

    assert rejected.status_code == 421
    assert localhost_rejected.status_code == 421
    assert allowed.status_code == 200


async def test_existing_rest_sync_endpoints_remain_unchanged(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    _, http, clock, _, _, _, _ = mcp_env
    headers = await _jwt_headers(http, "alice@example.com")
    area_id = str(uuid4())
    goal_id = str(uuid4())
    action_id = str(uuid4())

    area_put = await http.put(
        f"/areas/{area_id}",
        json={
            "name": "Salud",
            "color": "#81B29A",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    goal_put = await http.put(
        f"/goals/{goal_id}",
        json={
            "area_id": area_id,
            "title": "Correr",
            "why": None,
            "target_date": None,
            "metric_current": 0,
            "metric_target": 5,
            "metric_unit": "km",
            "weekly_hours_target": 2,
            "status": "active",
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )
    action_put = await http.put(
        f"/goal-actions/{action_id}",
        json={
            "goal_id": goal_id,
            "title": "Comprar tenis",
            "kind": "task",
            "done": False,
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=headers,
    )

    assert area_put.status_code == 200
    assert goal_put.status_code == 200
    assert action_put.status_code == 200
    assert (await http.get("/areas", headers=headers)).json()["areas"][0]["id"] == area_id
    assert (await http.get("/goals", headers=headers)).json()["goals"][0]["id"] == goal_id
    assert (await http.get("/goal-actions", headers=headers)).json()["goal_actions"][0][
        "id"
    ] == action_id
    assert (
        datetime.fromisoformat((await http.get("/goals", headers=headers)).json()["cursor"])
        == clock.current
    )


async def test_create_area_appends_last_returns_id_and_appears_in_sync_pull(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")

    async with _mcp_session(application, alice_token) as mcp:
        clock.current = T0 + timedelta(minutes=1)
        first = await mcp.call_tool("create_area", {"name": "  Salud  ", "color": "#E07A5F"})
        assert first.is_error is False
        assert first.structured_content is not None
        first_id = str(UUID(first.structured_content["id"]))
        assert first.structured_content["name"] == "Salud"
        assert first.structured_content["color"] == "#E07A5F"
        assert first.structured_content["position"] == 0
        assert datetime.fromisoformat(first.structured_content["updated_at"]) == clock.current

        clock.current = T0 + timedelta(minutes=2)
        second = await mcp.call_tool("create_area", {"name": "Carrera", "color": "#D4A373"})
        assert second.is_error is False
        assert second.structured_content is not None
        second_id = str(UUID(second.structured_content["id"]))
        assert second_id != first_id
        assert second.structured_content["position"] == 1

        listed = await mcp.call_tool("list_areas", {})
        assert listed.structured_content is not None
        assert [a["id"] for a in listed.structured_content["areas"]] == [first_id, second_id]

    pull = await http.get("/areas", params={"since": T0.isoformat()}, headers=alice_http)
    assert pull.status_code == 200
    pulled = pull.json()["areas"]
    assert [a["id"] for a in pulled] == [first_id, second_id]
    assert [a["position"] for a in pulled] == [0, 1]
    assert datetime.fromisoformat(pulled[1]["server_updated_at"]) == T0 + timedelta(minutes=2)


async def test_update_area_partial_update_foreign_not_found_and_validation(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    application, http, clock, alice_token, bob_token, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")

    async with _mcp_session(application, alice_token) as alice_mcp:
        created = await alice_mcp.call_tool("create_area", {"name": "Finanzas", "color": "#81B29A"})
        assert created.structured_content is not None
        area_id = created.structured_content["id"]

        clock.current = T0 + timedelta(minutes=1)
        only_name = await alice_mcp.call_tool(
            "update_area", {"area_id": area_id, "name": "Finanzas personales"}
        )
        assert only_name.is_error is False
        assert only_name.structured_content is not None
        assert only_name.structured_content["name"] == "Finanzas personales"
        assert only_name.structured_content["color"] == "#81B29A"
        assert only_name.structured_content["position"] == 0

        clock.current = T0 + timedelta(minutes=2)
        only_color = await alice_mcp.call_tool(
            "update_area", {"area_id": area_id, "color": "#12AB34"}
        )
        assert only_color.is_error is False
        assert only_color.structured_content is not None
        assert only_color.structured_content["name"] == "Finanzas personales"
        assert only_color.structured_content["color"] == "#12AB34"
        assert only_color.structured_content["position"] == 0

        for bad_call in (
            ("create_area", {"name": "   ", "color": "#E07A5F"}),
            ("create_area", {"name": "x" * 61, "color": "#E07A5F"}),
            ("create_area", {"name": "Ocio", "color": "not-a-hex"}),
            ("update_area", {"area_id": area_id, "name": ""}),
            ("update_area", {"area_id": area_id, "name": "x" * 61}),
            ("update_area", {"area_id": area_id, "color": "#12345"}),
        ):
            bad = await alice_mcp.call_tool(bad_call[0], bad_call[1])
            assert bad.is_error is True
            assert "traceback" not in _error_text(bad).lower()

    async with _mcp_session(application, bob_token) as bob_mcp:
        foreign = await bob_mcp.call_tool("update_area", {"area_id": area_id, "name": "Hijacked"})
        missing = await bob_mcp.call_tool(
            "update_area", {"area_id": str(uuid4()), "name": "Missing"}
        )
        for res in (foreign, missing):
            msg = _error_text(res).lower()
            assert "not found" in msg
            assert "traceback" not in msg

    pull = await http.get("/areas", headers=alice_http)
    assert pull.status_code == 200
    assert len(pull.json()["areas"]) == 1
    assert pull.json()["areas"][0]["name"] == "Finanzas personales"
    assert pull.json()["areas"][0]["color"] == "#12AB34"


async def test_area_tools_require_auth_token(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    _, http, _, _, _, _, _ = mcp_env
    headers = {"Accept": "application/json, text/event-stream"}
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "create_area", "arguments": {"name": "Salud", "color": "#E07A5F"}},
    }

    response = await http.post("/mcp", json=payload, headers=headers)

    assert response.status_code == 401


async def test_rest_put_areas_validation_and_responses_remain_unchanged(
    mcp_env: tuple[FastAPI, AsyncClient, FakeClock, str, str, UUID, UUID],
) -> None:
    _, http, _, _, _, _, _ = mcp_env
    alice_http = await _jwt_headers(http, "alice@example.com")
    bob_http = await _jwt_headers(http, "bob@example.com")
    area_id = str(uuid4())

    created = await http.put(
        f"/areas/{area_id}",
        json={
            "name": "  Salud  ",
            "color": "#E07A5F",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        },
        headers=alice_http,
    )
    assert created.status_code == 200
    assert created.json() == {
        "id": area_id,
        "name": "Salud",
        "color": "#E07A5F",
        "position": 0,
        "updated_at": T0.isoformat().replace("+00:00", "Z"),
        "deleted_at": None,
        "server_updated_at": T0.isoformat().replace("+00:00", "Z"),
    }

    foreign = await http.put(
        f"/areas/{area_id}",
        json={
            "name": "Hijacked",
            "color": "#111111",
            "position": 0,
            "updated_at": (T0 + timedelta(minutes=1)).isoformat(),
            "deleted_at": None,
        },
        headers=bob_http,
    )
    assert foreign.status_code == 404
    assert foreign.json() == {"detail": "Area not found"}

    for bad_field, bad_value in (
        ("name", "   "),
        ("name", "x" * 61),
        ("color", "red"),
        ("position", -1),
    ):
        payload: dict[str, Any] = {
            "name": "Salud",
            "color": "#E07A5F",
            "position": 0,
            "updated_at": T0.isoformat(),
            "deleted_at": None,
        }
        payload[bad_field] = bad_value
        invalid = await http.put(f"/areas/{uuid4()}", json=payload, headers=alice_http)
        assert invalid.status_code == 422
        assert invalid.json()["detail"][0]["loc"] == ["body", bad_field]
