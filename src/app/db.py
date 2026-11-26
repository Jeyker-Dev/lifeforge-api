from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(AsyncAttrs, DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM models."""


class TransactionScope:
    """Coordinates whether repository writes flush in a shared transaction or commit immediately."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._in_atomic_block = False

    async def finish_write(self) -> None:
        """Flush inside an active atomic block; otherwise commit immediately."""
        if self._in_atomic_block:
            await self._session.flush()
        else:
            await self._session.commit()

    @asynccontextmanager
    async def atomic(self) -> AsyncIterator[None]:
        """Execute multiple repository writes in a single commit-or-rollback transaction."""
        self._in_atomic_block = True
        try:
            yield
            await self._session.commit()
        except BaseException:
            await self._session.rollback()
            raise
        finally:
            self._in_atomic_block = False


def create_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine for the configured database URL."""
    return create_async_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the given engine."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async database session from the application state."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session
