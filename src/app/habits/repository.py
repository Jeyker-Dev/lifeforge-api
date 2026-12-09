from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
from app.habits.domain import Habit, HabitStatus
from app.habits.models import HabitModel


def _to_domain(model: HabitModel) -> Habit:
    return Habit(
        id=model.id,
        user_id=model.user_id,
        goal_id=model.goal_id,
        title=model.title,
        frequency_per_week=model.frequency_per_week,
        reminder_time=model.reminder_time,
        status=HabitStatus(model.status),
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


def _apply_fields(model: HabitModel, habit: Habit) -> None:
    model.goal_id = habit.goal_id
    model.title = habit.title
    model.frequency_per_week = habit.frequency_per_week
    model.reminder_time = habit.reminder_time
    model.status = str(habit.status)
    model.updated_at = habit.updated_at
    model.deleted_at = habit.deleted_at
    model.server_updated_at = habit.server_updated_at


class SqlAlchemyHabitRepository:
    """SQLAlchemy implementation of HabitRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, habit_id: UUID) -> Habit | None:
        model = await self._session.get(HabitModel, habit_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def exists_for_user(self, habit_id: UUID, user_id: UUID) -> bool:
        stmt = select(HabitModel.id).where(HabitModel.id == habit_id, HabitModel.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def save(self, habit: Habit) -> Habit:
        model = await self._session.get(HabitModel, habit.id)
        if model is None:
            model = HabitModel(id=habit.id, user_id=habit.user_id)
            self._session.add(model)
        _apply_fields(model, habit)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Habit]:
        stmt = select(HabitModel).where(HabitModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(HabitModel.server_updated_at > since)
        stmt = stmt.order_by(HabitModel.server_updated_at, HabitModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
