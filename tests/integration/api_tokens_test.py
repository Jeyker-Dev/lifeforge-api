import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import Connection, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api_tokens.models import ApiTokenModel
from app.api_tokens.repository import SqlAlchemyApiTokenRepository
from app.api_tokens.service import ApiTokenService
from app.auth.passwords import PasswordHasher
from app.config import Settings
from app.db import create_session_factory
from app.main import create_app
from app.users.repository import SqlAlchemyUserRepository
from app.users.service import UserService

TEST_JWT_SECRET = "test-secret-key-with-at-least-32-chars"


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


def _alembic_config(database_url: str) -> Config:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def _get_table_names(conn: Connection) -> set[str]:
    return set(inspect(conn).get_table_names())


def _get_columns(conn: Connection, table: str) -> dict[str, dict[str, object]]:
    return {col["name"]: dict(col) for col in inspect(conn).get_columns(table)}


def _has_unique_column(conn: Connection, table: str, column: str) -> bool:
    inspector = inspect(conn)
    uniques = inspector.get_unique_constraints(table)
    indexes = inspector.get_indexes(table)
    return any(uc["column_names"] == [column] for uc in uniques) or any(
        idx.get("unique") and idx["column_names"] == [column] for idx in indexes
    )


def _has_index_on(conn: Connection, table: str, column: str) -> bool:
    indexes = inspect(conn).get_indexes(table)
    return any(idx["column_names"] == [column] for idx in indexes)


@pytest.fixture
async def migrated_db_url(test_database_url: str, ensure_test_database: None) -> AsyncIterator[str]:
    _ = ensure_test_database
    cfg = _alembic_config(test_database_url)
    await asyncio.to_thread(command.upgrade, cfg, "head")

    engine = create_async_engine(test_database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE api_tokens, refresh_tokens, users CASCADE"))
        yield test_database_url
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE api_tokens, refresh_tokens, users CASCADE"))
        await engine.dispose()


def _build_services(session: AsyncSession, clock: FakeClock) -> tuple[UserService, ApiTokenService]:
    users = UserService(
        users=SqlAlchemyUserRepository(session),
        hasher=PasswordHasher(),
        clock=clock,
    )
    tokens = ApiTokenService(
        tokens=SqlAlchemyApiTokenRepository(session),
        users=users,
        clock=clock,
    )
    return users, tokens


@pytest.mark.usefixtures("ensure_test_database")
async def test_api_tokens_migration_up_and_down(test_database_url: str) -> None:
    cfg = _alembic_config(test_database_url)
    await asyncio.to_thread(command.downgrade, cfg, "b46c91c94921")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    engine = create_async_engine(test_database_url)
    try:
        async with engine.connect() as conn:
            tables = await conn.run_sync(_get_table_names)
            assert "api_tokens" in tables

            cols = await conn.run_sync(_get_columns, "api_tokens")
            assert set(cols) == {
                "id",
                "user_id",
                "name",
                "token_hash",
                "prefix",
                "created_at",
                "last_used_at",
                "revoked_at",
            }
            assert cols["last_used_at"]["nullable"] is True
            assert cols["revoked_at"]["nullable"] is True
            assert await conn.run_sync(_has_unique_column, "api_tokens", "token_hash")
            assert await conn.run_sync(_has_index_on, "api_tokens", "user_id")

            fks = await conn.run_sync(lambda c: inspect(c).get_foreign_keys("api_tokens"))
            assert len(fks) == 1
            assert fks[0]["referred_table"] == "users"
            assert fks[0]["referred_columns"] == ["id"]
            assert fks[0]["constrained_columns"] == ["user_id"]
            assert fks[0]["options"].get("ondelete") == "CASCADE"

        await asyncio.to_thread(command.downgrade, cfg, "b46c91c94921")

        async with engine.connect() as conn:
            tables_after = await conn.run_sync(_get_table_names)
            assert "api_tokens" not in tables_after
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
        await engine.dispose()


async def test_api_tokens_cascade_delete_when_user_is_deleted(migrated_db_url: str) -> None:
    clock = FakeClock(datetime(2026, 11, 26, 10, 0, tzinfo=UTC))
    engine = create_async_engine(migrated_db_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, tokens = _build_services(session, clock)
            user = await users.create_user("alice@example.com", "correct-horse-12")
            created = await tokens.create(user_id=user.id, name="Cascade test")
            assert await tokens.verify(created.plain_token) == user.id

        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})

        async with session_factory() as session:
            _, tokens = _build_services(session, clock)
            assert await tokens.verify(created.plain_token) is None

        async with engine.connect() as conn:
            count = (await conn.execute(text("SELECT COUNT(*) FROM api_tokens"))).scalar_one()
            assert count == 0
    finally:
        await engine.dispose()


async def test_api_tokens_token_hash_column_is_unique(migrated_db_url: str) -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    clock = FakeClock(now)
    engine = create_async_engine(migrated_db_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, _ = _build_services(session, clock)
            user = await users.create_user("alice@example.com", "correct-horse-12")

        async with session_factory() as session:
            session.add(
                ApiTokenModel(
                    id=uuid4(),
                    user_id=user.id,
                    name="First",
                    token_hash="a" * 64,
                    prefix="lfk_first123",
                    created_at=now,
                    last_used_at=None,
                    revoked_at=None,
                )
            )
            await session.commit()

        async with session_factory() as session:
            session.add(
                ApiTokenModel(
                    id=uuid4(),
                    user_id=user.id,
                    name="Duplicate",
                    token_hash="a" * 64,
                    prefix="lfk_second12",
                    created_at=now,
                    last_used_at=None,
                    revoked_at=None,
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
    finally:
        await engine.dispose()


async def test_jwt_login_and_refresh_flow_is_unchanged(migrated_db_url: str) -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    clock = FakeClock(now)
    engine = create_async_engine(migrated_db_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, _ = _build_services(session, clock)
            user = await users.create_user("alice@example.com", "correct-horse-12")
    finally:
        await engine.dispose()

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
        login_response = await client.post(
            "/auth/token",
            data={"username": "alice@example.com", "password": "correct-horse-12"},
        )
        assert login_response.status_code == 200
        login_tokens = login_response.json()

        clock.current = now + timedelta(minutes=1)
        refresh_response = await client.post(
            "/auth/refresh",
            json={"refresh_token": login_tokens["refresh_token"]},
        )
        assert refresh_response.status_code == 200
        refreshed_tokens = refresh_response.json()
        assert refreshed_tokens["access_token"] != ""
        assert refreshed_tokens["refresh_token"] != login_tokens["refresh_token"]

        me_response = await client.get(
            "/users/me",
            headers={"Authorization": f"Bearer {refreshed_tokens['access_token']}"},
        )
        assert me_response.status_code == 200
        assert me_response.json()["id"] == str(user.id)


async def test_api_tokens_service_verify_and_revoke_against_postgres(migrated_db_url: str) -> None:
    created_at = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    clock = FakeClock(created_at)
    engine = create_async_engine(migrated_db_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, tokens = _build_services(session, clock)
            user = await users.create_user("alice@example.com", "correct-horse-12")
            created = await tokens.create(user_id=user.id, name="MCP client")

            used_at = created_at + timedelta(minutes=15)
            clock.current = used_at
            assert await tokens.verify(created.plain_token) == user.id

            listed = await tokens.list(user_id=user.id)
            assert len(listed) == 1
            assert listed[0].last_used_at == used_at
            assert not hasattr(listed[0], "token_hash")

            revoke_at = created_at + timedelta(minutes=30)
            clock.current = revoke_at
            revoked = await tokens.revoke(user_id=user.id, token_id=created.token.id)
            assert revoked.revoked_at == revoke_at
            assert await tokens.verify(created.plain_token) is None
    finally:
        await engine.dispose()
