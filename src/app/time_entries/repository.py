from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
from app.time_entries.domain import TimeEntry
from app.time_entries.models import TimeEntryModel


def _to_domain(model: TimeEntryModel) -> TimeEntry:
    return TimeEntry(
        id=model.id,
        user_id=model.user_id,
        started_at=model.started_at,
        ended_at=model.ended_at,
        goal_id=model.goal_id,
        block_id=model.block_id,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


class SqlAlchemyTimeEntryRepository:
    """SQLAlchemy implementation of TimeEntryRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, entry_id: UUID) -> TimeEntry | None:
        model = await self._session.get(TimeEntryModel, entry_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def save(self, entry: TimeEntry) -> TimeEntry:
        model = await self._session.get(TimeEntryModel, entry.id)
        if model is None:
            model = TimeEntryModel(id=entry.id, user_id=entry.user_id)
            self._session.add(model)
        model.started_at = entry.started_at
        model.ended_at = entry.ended_at
        model.goal_id = entry.goal_id
        model.block_id = entry.block_id
        model.updated_at = entry.updated_at
        model.deleted_at = entry.deleted_at
        model.server_updated_at = entry.server_updated_at
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeEntry]:
        stmt = select(TimeEntryModel).where(TimeEntryModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(TimeEntryModel.server_updated_at > since)
        stmt = stmt.order_by(TimeEntryModel.server_updated_at, TimeEntryModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
