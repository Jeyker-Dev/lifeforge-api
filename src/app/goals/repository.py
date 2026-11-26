from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
from app.goals.domain import Goal, GoalStatus
from app.goals.models import GoalModel


def _to_domain(model: GoalModel) -> Goal:
    return Goal(
        id=model.id,
        user_id=model.user_id,
        area_id=model.area_id,
        title=model.title,
        why=model.why,
        target_date=model.target_date,
        metric_current=model.metric_current,
        metric_target=model.metric_target,
        metric_unit=model.metric_unit,
        weekly_hours_target=model.weekly_hours_target,
        status=GoalStatus(model.status),
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


class SqlAlchemyGoalRepository:
    """SQLAlchemy implementation of GoalRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, goal_id: UUID) -> Goal | None:
        model = await self._session.get(GoalModel, goal_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def get_active(self, goal_id: UUID, user_id: UUID) -> Goal | None:
        stmt = select(GoalModel).where(
            GoalModel.id == goal_id,
            GoalModel.user_id == user_id,
            GoalModel.deleted_at.is_(None),
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_domain(model) if model is not None else None

    async def list_active(
        self,
        user_id: UUID,
        *,
        area_id: UUID | None = None,
        status: GoalStatus | None = None,
    ) -> list[Goal]:
        stmt = select(GoalModel).where(
            GoalModel.user_id == user_id,
            GoalModel.deleted_at.is_(None),
        )
        if area_id is not None:
            stmt = stmt.where(GoalModel.area_id == area_id)
        if status is not None:
            stmt = stmt.where(GoalModel.status == str(status))
        stmt = stmt.order_by(GoalModel.updated_at.desc(), GoalModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def exists_for_user(self, goal_id: UUID, user_id: UUID) -> bool:
        stmt = select(GoalModel.id).where(GoalModel.id == goal_id, GoalModel.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def save(self, goal: Goal) -> Goal:
        model = await self._session.get(GoalModel, goal.id)
        if model is None:
            model = GoalModel(id=goal.id, user_id=goal.user_id)
            self._session.add(model)
        model.area_id = goal.area_id
        model.title = goal.title
        model.why = goal.why
        model.target_date = goal.target_date
        model.metric_current = goal.metric_current
        model.metric_target = goal.metric_target
        model.metric_unit = goal.metric_unit
        model.weekly_hours_target = goal.weekly_hours_target
        model.status = str(goal.status)
        model.updated_at = goal.updated_at
        model.deleted_at = goal.deleted_at
        model.server_updated_at = goal.server_updated_at
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Goal]:
        stmt = select(GoalModel).where(GoalModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(GoalModel.server_updated_at > since)
        stmt = stmt.order_by(GoalModel.server_updated_at, GoalModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
