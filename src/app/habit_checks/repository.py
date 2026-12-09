from datetime import date as calendar_date
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
from app.habit_checks.domain import HabitCheck
from app.habit_checks.models import HabitCheckModel


def _to_domain(model: HabitCheckModel) -> HabitCheck:
    return HabitCheck(
        id=model.id,
        user_id=model.user_id,
        habit_id=model.habit_id,
        date=model.date,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


def _apply_fields(model: HabitCheckModel, check: HabitCheck) -> None:
    model.habit_id = check.habit_id
    model.date = check.date
    model.updated_at = check.updated_at
    model.deleted_at = check.deleted_at
    model.server_updated_at = check.server_updated_at


class SqlAlchemyHabitCheckRepository:
    """SQLAlchemy implementation of HabitCheckRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, check_id: UUID) -> HabitCheck | None:
        model = await self._session.get(HabitCheckModel, check_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def exists_for_habit_and_date(
        self,
        habit_id: UUID,
        check_date: calendar_date,
        *,
        exclude_check_id: UUID,
    ) -> bool:
        stmt = (
            select(HabitCheckModel.id)
            .where(
                HabitCheckModel.habit_id == habit_id,
                HabitCheckModel.date == check_date,
                HabitCheckModel.id != exclude_check_id,
            )
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def save(self, check: HabitCheck) -> HabitCheck:
        model = await self._session.get(HabitCheckModel, check.id)
        if model is None:
            model = HabitCheckModel(id=check.id, user_id=check.user_id)
            self._session.add(model)
        _apply_fields(model, check)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[HabitCheck]:
        stmt = select(HabitCheckModel).where(HabitCheckModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(HabitCheckModel.server_updated_at > since)
        stmt = stmt.order_by(HabitCheckModel.server_updated_at, HabitCheckModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
