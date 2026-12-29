import asyncio
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.db import Base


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


@pytest.mark.usefixtures("ensure_test_database")
async def test_initial_migration_creates_and_drops_auth_tables(
    test_database_url: str,
) -> None:
    cfg = _alembic_config(test_database_url)
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    engine = create_async_engine(test_database_url)
    try:
        async with engine.connect() as conn:
            tables = await conn.run_sync(_get_table_names)
            assert {"users", "refresh_tokens"}.issubset(tables)

            users_cols = await conn.run_sync(_get_columns, "users")
            assert set(users_cols) == {
                "id",
                "email",
                "password_hash",
                "is_active",
                "created_at",
                "updated_at",
            }
            assert users_cols["is_active"]["nullable"] is False
            assert await conn.run_sync(_has_unique_column, "users", "email")

            rt_cols = await conn.run_sync(_get_columns, "refresh_tokens")
            assert set(rt_cols) == {
                "id",
                "user_id",
                "family_id",
                "token_hash",
                "expires_at",
                "revoked_at",
                "created_at",
            }
            assert rt_cols["revoked_at"]["nullable"] is True
            assert await conn.run_sync(_has_unique_column, "refresh_tokens", "token_hash")
            assert await conn.run_sync(_has_index_on, "refresh_tokens", "user_id")
            assert await conn.run_sync(_has_index_on, "refresh_tokens", "family_id")

            fks = await conn.run_sync(lambda c: inspect(c).get_foreign_keys("refresh_tokens"))
            assert len(fks) == 1
            assert fks[0]["referred_table"] == "users"
            assert fks[0]["referred_columns"] == ["id"]
            assert fks[0]["constrained_columns"] == ["user_id"]
            assert fks[0]["options"].get("ondelete") == "CASCADE"

        await asyncio.to_thread(command.downgrade, cfg, "base")

        async with engine.connect() as conn:
            tables_after = await conn.run_sync(_get_table_names)
            assert "users" not in tables_after
            assert "refresh_tokens" not in tables_after
    finally:
        await engine.dispose()
        assert Base.metadata is not None


async def _fetch_goal_metric(
    conn: AsyncConnection,
    goal_id: UUID,
) -> tuple[float | None, float | None, str | None]:
    row = (
        await conn.execute(
            text("SELECT metric_current, metric_target, metric_unit FROM goals WHERE id = :id"),
            {"id": goal_id},
        )
    ).one()
    return (row[0], row[1], row[2])


@pytest.mark.usefixtures("ensure_test_database")
async def test_goals_metric_nullable_migration_preserves_rows_and_reverts(
    test_database_url: str,
) -> None:
    cfg = _alembic_config(test_database_url)
    previous_revision = "b094dcc89286"
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, previous_revision)

    engine = create_async_engine(test_database_url)
    user_id = uuid4()
    area_id = uuid4()
    existing_goal_id = uuid4()
    null_metric_goal_id = uuid4()
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    try:
        async with engine.begin() as conn:
            before_cols = await conn.run_sync(_get_columns, "goals")
            assert before_cols["metric_current"]["nullable"] is False
            assert before_cols["metric_target"]["nullable"] is False
            assert before_cols["metric_unit"]["nullable"] is False

            await conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, password_hash, is_active, created_at, updated_at) "
                    "VALUES (:id, 'migr@example.com', 'hash', true, :now, :now)"
                ),
                {"id": user_id, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO areas "
                    "(id, user_id, name, color, position, updated_at, server_updated_at) "
                    "VALUES (:id, :user_id, 'Carrera', '#D4A373', 0, :now, :now)"
                ),
                {"id": area_id, "user_id": user_id, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO goals "
                    "(id, user_id, area_id, title, metric_current, metric_target, metric_unit, "
                    "weekly_hours_target, status, updated_at, server_updated_at) "
                    "VALUES (:id, :user_id, :area_id, 'Conseguir trabajo', "
                    "3.0, 10.0, 'entrevistas', 8.0, 'active', :now, :now)"
                ),
                {"id": existing_goal_id, "user_id": user_id, "area_id": area_id, "now": now},
            )

        await asyncio.to_thread(command.upgrade, cfg, "head")

        async with engine.begin() as conn:
            after_cols = await conn.run_sync(_get_columns, "goals")
            assert after_cols["metric_current"]["nullable"] is True
            assert after_cols["metric_target"]["nullable"] is True
            assert after_cols["metric_unit"]["nullable"] is True

            assert await _fetch_goal_metric(conn, existing_goal_id) == (3.0, 10.0, "entrevistas")

            await conn.execute(
                text(
                    "INSERT INTO goals "
                    "(id, user_id, area_id, title, metric_current, metric_target, metric_unit, "
                    "weekly_hours_target, status, updated_at, server_updated_at) "
                    "VALUES (:id, :user_id, :area_id, 'Segundo trabajo', NULL, NULL, NULL, "
                    "5.0, 'active', :now, :now)"
                ),
                {"id": null_metric_goal_id, "user_id": user_id, "area_id": area_id, "now": now},
            )
            assert await _fetch_goal_metric(conn, null_metric_goal_id) == (None, None, None)

            await conn.execute(
                text("DELETE FROM goals WHERE id = :id"),
                {"id": null_metric_goal_id},
            )

        await asyncio.to_thread(command.downgrade, cfg, previous_revision)

        async with engine.connect() as conn:
            reverted_cols = await conn.run_sync(_get_columns, "goals")
            assert reverted_cols["metric_current"]["nullable"] is False
            assert reverted_cols["metric_target"]["nullable"] is False
            assert reverted_cols["metric_unit"]["nullable"] is False

            assert await _fetch_goal_metric(conn, existing_goal_id) == (3.0, 10.0, "entrevistas")

        await asyncio.to_thread(command.downgrade, cfg, "base")
    finally:
        await engine.dispose()


def _has_unique_columns(conn: Connection, table: str, columns: list[str]) -> bool:
    inspector = inspect(conn)
    uniques = inspector.get_unique_constraints(table)
    indexes = inspector.get_indexes(table)
    return any(uc["column_names"] == columns for uc in uniques) or any(
        idx.get("unique") and idx["column_names"] == columns for idx in indexes
    )


def _has_index_columns(conn: Connection, table: str, columns: list[str]) -> bool:
    indexes = inspect(conn).get_indexes(table)
    return any(idx["column_names"] == columns for idx in indexes)


async def _seed_goal_for_habits_migration(
    conn: AsyncConnection,
    user_id: UUID,
    area_id: UUID,
    goal_id: UUID,
    now: datetime,
) -> None:
    await conn.execute(
        text(
            "INSERT INTO users "
            "(id, email, password_hash, is_active, created_at, updated_at) "
            "VALUES (:id, 'habits-migr@example.com', 'hash', true, :now, :now)"
        ),
        {"id": user_id, "now": now},
    )
    await conn.execute(
        text(
            "INSERT INTO areas "
            "(id, user_id, name, color, position, updated_at, server_updated_at) "
            "VALUES (:id, :user_id, 'Salud', '#E07A5F', 0, :now, :now)"
        ),
        {"id": area_id, "user_id": user_id, "now": now},
    )
    await conn.execute(
        text(
            "INSERT INTO goals "
            "(id, user_id, area_id, title, metric_current, metric_target, metric_unit, "
            "weekly_hours_target, status, updated_at, server_updated_at) "
            "VALUES (:id, :user_id, :area_id, 'Correr', 0.0, 10.0, 'km', 3.0, 'active', "
            ":now, :now)"
        ),
        {"id": goal_id, "user_id": user_id, "area_id": area_id, "now": now},
    )


async def _assert_habits_schema(conn: AsyncConnection) -> None:
    habit_cols = await conn.run_sync(_get_columns, "habits")
    assert set(habit_cols) == {
        "id",
        "user_id",
        "goal_id",
        "title",
        "frequency_per_week",
        "reminder_time",
        "status",
        "updated_at",
        "deleted_at",
        "server_updated_at",
    }
    assert habit_cols["reminder_time"]["nullable"] is True
    assert habit_cols["deleted_at"]["nullable"] is True
    assert habit_cols["title"]["nullable"] is False
    assert habit_cols["frequency_per_week"]["nullable"] is False
    assert habit_cols["status"]["nullable"] is False
    assert await conn.run_sync(_has_index_columns, "habits", ["goal_id"])
    assert await conn.run_sync(_has_index_columns, "habits", ["user_id", "server_updated_at"])


async def _assert_habit_checks_schema(conn: AsyncConnection) -> None:
    check_cols = await conn.run_sync(_get_columns, "habit_checks")
    assert set(check_cols) == {
        "id",
        "user_id",
        "habit_id",
        "date",
        "updated_at",
        "deleted_at",
        "server_updated_at",
    }
    assert check_cols["deleted_at"]["nullable"] is True
    assert check_cols["date"]["nullable"] is False
    assert await conn.run_sync(_has_unique_columns, "habit_checks", ["habit_id", "date"])
    assert await conn.run_sync(_has_index_columns, "habit_checks", ["habit_id"])
    assert await conn.run_sync(_has_index_columns, "habit_checks", ["user_id", "server_updated_at"])


@pytest.mark.usefixtures("ensure_test_database")
async def test_habits_and_habit_checks_migration_creates_tables_and_reverts(
    test_database_url: str,
) -> None:
    cfg = _alembic_config(test_database_url)
    previous_revision = "79ab9c24d8d9"
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, previous_revision)

    engine = create_async_engine(test_database_url)
    user_id = uuid4()
    area_id = uuid4()
    goal_id = uuid4()
    habit_id = uuid4()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    check_date = date(2026, 12, 9)
    try:
        async with engine.begin() as conn:
            before_tables = await conn.run_sync(_get_table_names)
            assert "habits" not in before_tables
            assert "habit_checks" not in before_tables
            await _seed_goal_for_habits_migration(conn, user_id, area_id, goal_id, now)

        await asyncio.to_thread(command.upgrade, cfg, "head")

        async with engine.begin() as conn:
            after_tables = await conn.run_sync(_get_table_names)
            assert {"habits", "habit_checks"}.issubset(after_tables)
            await _assert_habits_schema(conn)
            await _assert_habit_checks_schema(conn)

            await conn.execute(
                text(
                    "INSERT INTO habits "
                    "(id, user_id, goal_id, title, frequency_per_week, reminder_time, status, "
                    "updated_at, deleted_at, server_updated_at) "
                    "VALUES (:id, :user_id, :goal_id, 'Salir a correr', 3, '07:30', 'active', "
                    ":now, NULL, :now)"
                ),
                {"id": habit_id, "user_id": user_id, "goal_id": goal_id, "now": now},
            )
            await conn.execute(
                text(
                    "INSERT INTO habit_checks "
                    "(id, user_id, habit_id, date, updated_at, deleted_at, server_updated_at) "
                    "VALUES (:id, :user_id, :habit_id, :date, :now, NULL, :now)"
                ),
                {
                    "id": uuid4(),
                    "user_id": user_id,
                    "habit_id": habit_id,
                    "date": check_date,
                    "now": now,
                },
            )

        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO habit_checks "
                        "(id, user_id, habit_id, date, updated_at, deleted_at, server_updated_at) "
                        "VALUES (:id, :user_id, :habit_id, :date, :now, NULL, :now)"
                    ),
                    {
                        "id": uuid4(),
                        "user_id": user_id,
                        "habit_id": habit_id,
                        "date": check_date,
                        "now": now,
                    },
                )

        await asyncio.to_thread(command.downgrade, cfg, previous_revision)

        async with engine.connect() as conn:
            reverted_tables = await conn.run_sync(_get_table_names)
            assert "habits" not in reverted_tables
            assert "habit_checks" not in reverted_tables
            goal_row = (
                await conn.execute(text("SELECT title FROM goals WHERE id = :id"), {"id": goal_id})
            ).one()
            assert goal_row[0] == "Correr"

        await asyncio.to_thread(command.downgrade, cfg, "base")
    finally:
        await engine.dispose()


@pytest.mark.usefixtures("ensure_test_database")
async def test_weekly_reviews_migration_creates_and_drops_table(
    test_database_url: str,
) -> None:
    cfg = _alembic_config(test_database_url)
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, "head")

    engine = create_async_engine(test_database_url)
    try:
        async with engine.connect() as conn:
            assert "weekly_reviews" in await conn.run_sync(_get_table_names)
            columns = await conn.run_sync(_get_columns, "weekly_reviews")
            assert set(columns) == {
                "id",
                "user_id",
                "week_start",
                "neglected_areas",
                "lesson",
                "updated_at",
                "deleted_at",
                "server_updated_at",
            }
            assert columns["lesson"]["nullable"] is True
            assert columns["deleted_at"]["nullable"] is True
            assert columns["neglected_areas"]["nullable"] is False
            assert await conn.run_sync(
                _has_unique_columns, "weekly_reviews", ["user_id", "week_start"]
            )

        await asyncio.to_thread(command.downgrade, cfg, "-1")

        async with engine.connect() as conn:
            tables = await conn.run_sync(_get_table_names)
            assert "weekly_reviews" not in tables
            assert "habit_checks" in tables

        await asyncio.to_thread(command.downgrade, cfg, "base")
    finally:
        await engine.dispose()
