import pytest
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy.orm import DeclarativeBase

from app.db import Base, TransactionScope, create_engine, create_session_factory

TEST_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5432/app"


def test_base_inherits_from_async_attrs_and_declarative_base() -> None:
    assert issubclass(Base, AsyncAttrs)
    assert issubclass(Base, DeclarativeBase)


def test_create_engine_returns_async_engine_with_url() -> None:
    engine = create_engine(TEST_DATABASE_URL)

    assert isinstance(engine, AsyncEngine)
    assert engine.url.drivername == "postgresql+asyncpg"
    assert engine.url.database == "app"


def test_create_session_factory_configures_async_session() -> None:
    engine = create_engine(TEST_DATABASE_URL)

    session_factory = create_session_factory(engine)

    assert isinstance(session_factory, async_sessionmaker)
    assert session_factory.kw.get("expire_on_commit") is False
    session = session_factory()
    assert isinstance(session, AsyncSession)


class _FakeAsyncSession:
    def __init__(self) -> None:
        self.events: list[str] = []

    async def flush(self) -> None:
        self.events.append("flush")

    async def commit(self) -> None:
        self.events.append("commit")

    async def rollback(self) -> None:
        self.events.append("rollback")


async def test_transaction_scope_commits_outside_atomic_and_batches_inside() -> None:
    fake_session = _FakeAsyncSession()
    tx = TransactionScope(fake_session)  # type: ignore[arg-type]

    await tx.finish_write()
    assert fake_session.events == ["commit"]

    fake_session.events.clear()
    async with tx.atomic():
        await tx.finish_write()
        await tx.finish_write()
    assert fake_session.events == ["flush", "flush", "commit"]

    fake_session.events.clear()
    await tx.finish_write()
    assert fake_session.events == ["commit"]


async def test_transaction_scope_rolls_back_on_error_inside_atomic() -> None:
    fake_session = _FakeAsyncSession()
    tx = TransactionScope(fake_session)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="boom"):
        async with tx.atomic():
            await tx.finish_write()
            raise RuntimeError("boom")

    assert fake_session.events == ["flush", "rollback"]
    fake_session.events.clear()
    await tx.finish_write()
    assert fake_session.events == ["commit"]
