from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
from app.time_blocks.domain import (
    ProtectedBlockKind,
    TimeBlock,
    TimeBlockKind,
    TimeBlockSlot,
)
from app.time_blocks.models import TimeBlockModel


def _to_domain(model: TimeBlockModel) -> TimeBlock:
    return TimeBlock(
        id=model.id,
        user_id=model.user_id,
        date=model.date,
        start_at=model.start_at,
        end_at=model.end_at,
        kind=TimeBlockKind(model.kind),
        goal_id=model.goal_id,
        goal_action_id=model.goal_action_id,
        protected_kind=(
            ProtectedBlockKind(model.protected_kind) if model.protected_kind is not None else None
        ),
        title=model.title,
        note=model.note,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


def _apply_fields(model: TimeBlockModel, block: TimeBlock) -> None:
    model.date = block.date
    model.start_at = block.start_at
    model.end_at = block.end_at
    model.kind = str(block.kind)
    model.goal_id = block.goal_id
    model.goal_action_id = block.goal_action_id
    model.protected_kind = str(block.protected_kind) if block.protected_kind is not None else None
    model.title = block.title
    model.note = block.note
    model.updated_at = block.updated_at
    model.deleted_at = block.deleted_at
    model.server_updated_at = block.server_updated_at


class SqlAlchemyTimeBlockRepository:
    """SQLAlchemy implementation of TimeBlockRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, block_id: UUID) -> TimeBlock | None:
        model = await self._session.get(TimeBlockModel, block_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def exists_for_user(self, block_id: UUID, user_id: UUID) -> bool:
        stmt = select(TimeBlockModel.id).where(
            TimeBlockModel.id == block_id,
            TimeBlockModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def has_overlap(
        self,
        user_id: UUID,
        slot: TimeBlockSlot,
        *,
        exclude_block_id: UUID,
    ) -> bool:
        stmt = (
            select(TimeBlockModel.id)
            .where(
                TimeBlockModel.user_id == user_id,
                TimeBlockModel.date == slot.date,
                TimeBlockModel.deleted_at.is_(None),
                TimeBlockModel.id != exclude_block_id,
                TimeBlockModel.start_at < slot.end_at,
                TimeBlockModel.end_at > slot.start_at,
            )
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_future_for_goal(
        self,
        goal_id: UUID,
        user_id: UUID,
        *,
        after: datetime,
    ) -> list[TimeBlock]:
        stmt = (
            select(TimeBlockModel)
            .where(
                TimeBlockModel.goal_id == goal_id,
                TimeBlockModel.user_id == user_id,
                TimeBlockModel.deleted_at.is_(None),
                TimeBlockModel.start_at > after,
            )
            .order_by(TimeBlockModel.start_at, TimeBlockModel.id)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def save(self, block: TimeBlock) -> TimeBlock:
        model = await self._session.get(TimeBlockModel, block.id)
        if model is None:
            model = TimeBlockModel(id=block.id, user_id=block.user_id)
            self._session.add(model)
        _apply_fields(model, block)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def save_many(self, blocks: list[TimeBlock]) -> list[TimeBlock]:
        if not blocks:
            return []
        ids = [block.id for block in blocks]
        stmt = select(TimeBlockModel).where(TimeBlockModel.id.in_(ids))
        result = await self._session.execute(stmt)
        models_by_id = {model.id: model for model in result.scalars()}
        saved_models: list[TimeBlockModel] = []
        for block in blocks:
            model = models_by_id.get(block.id)
            if model is None:
                model = TimeBlockModel(id=block.id, user_id=block.user_id)
                self._session.add(model)
            _apply_fields(model, block)
            saved_models.append(model)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return [_to_domain(model) for model in saved_models]

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[TimeBlock]:
        stmt = select(TimeBlockModel).where(TimeBlockModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(TimeBlockModel.server_updated_at > since)
        stmt = stmt.order_by(TimeBlockModel.server_updated_at, TimeBlockModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
