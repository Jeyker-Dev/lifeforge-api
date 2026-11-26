import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.auth.passwords import PasswordHasher

SCRIPT_PATH = Path("scripts/api_tokens.py")
TEST_JWT_SECRET = "test-secret-key-with-at-least-32-chars"


@pytest.fixture
async def migrated_test_db(
    test_database_url: str, ensure_test_database: None
) -> AsyncIterator[str]:
    _ = ensure_test_database
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", test_database_url)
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


async def _insert_user(database_url: str, email: str) -> str:
    user_id = str(uuid4())
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    password_hash = PasswordHasher().hash("correct-horse-12")
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, password_hash, is_active, created_at, updated_at) "
                    "VALUES (:id, :email, :password_hash, true, :created_at, :updated_at)"
                ),
                {
                    "id": user_id,
                    "email": email,
                    "password_hash": password_hash,
                    "created_at": now,
                    "updated_at": now,
                },
            )
    finally:
        await engine.dispose()
    return user_id


def _run_api_tokens(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["JWT_SECRET"] = TEST_JWT_SECRET
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


async def test_api_tokens_script_create_list_and_revoke(migrated_test_db: str) -> None:
    await _insert_user(migrated_test_db, "alice@example.com")

    created = await asyncio.to_thread(
        _run_api_tokens,
        migrated_test_db,
        "create",
        "--email",
        "  ALICE@Example.com ",
        "--name",
        "Claude Code",
    )
    assert created.returncode == 0
    assert "lfk_" in created.stdout
    assert "will not be shown again" in created.stdout.lower()

    engine = create_async_engine(migrated_test_db)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT id, name, prefix, token_hash, revoked_at FROM api_tokens")
                )
            ).one()
            token_id = str(row.id)
            assert row.name == "Claude Code"
            assert row.prefix.startswith("lfk_")
            assert row.token_hash not in created.stdout
            assert row.revoked_at is None
    finally:
        await engine.dispose()

    listed = await asyncio.to_thread(
        _run_api_tokens,
        migrated_test_db,
        "list",
        "--email",
        "alice@example.com",
    )
    assert listed.returncode == 0
    assert token_id in listed.stdout
    assert "Claude Code" in listed.stdout
    assert row.prefix in listed.stdout
    assert row.token_hash not in listed.stdout

    revoked = await asyncio.to_thread(
        _run_api_tokens,
        migrated_test_db,
        "revoke",
        "--email",
        "alice@example.com",
        "--id",
        token_id,
    )
    assert revoked.returncode == 0
    assert token_id in revoked.stdout

    engine = create_async_engine(migrated_test_db)
    try:
        async with engine.connect() as conn:
            revoked_at = (
                await conn.execute(
                    text("SELECT revoked_at FROM api_tokens WHERE id = :id"),
                    {"id": token_id},
                )
            ).scalar_one()
            assert revoked_at is not None
    finally:
        await engine.dispose()


async def test_api_tokens_script_rejects_other_users_token_without_traceback(
    migrated_test_db: str,
) -> None:
    await _insert_user(migrated_test_db, "alice@example.com")
    await _insert_user(migrated_test_db, "bob@example.com")

    created = await asyncio.to_thread(
        _run_api_tokens,
        migrated_test_db,
        "create",
        "--email",
        "alice@example.com",
        "--name",
        "Alice CLI",
    )
    assert created.returncode == 0

    engine = create_async_engine(migrated_test_db)
    try:
        async with engine.connect() as conn:
            token_id = str((await conn.execute(text("SELECT id FROM api_tokens"))).scalar_one())
    finally:
        await engine.dispose()

    wrong_owner = await asyncio.to_thread(
        _run_api_tokens,
        migrated_test_db,
        "revoke",
        "--email",
        "bob@example.com",
        "--id",
        token_id,
    )
    assert wrong_owner.returncode != 0
    assert "Traceback" not in wrong_owner.stderr
    assert wrong_owner.stderr.strip() != ""
