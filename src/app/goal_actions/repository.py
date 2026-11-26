from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.goal_actions.domain import GoalAction, GoalActionKind
from app.goal_actions.models import GoalActionModel


def _to_domain(model: GoalActionModel) -> GoalAction:
    return GoalAction(
        id=model.id,
        user_id=model.user_id,
        goal_id=model.goal_id,
        title=model.title,
        kind=GoalActionKind(model.kind),
        done=model.done,
        position=model.position,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


class SqlAlchemyGoalActionRepository:
    """SQLAlchemy implementation of GoalActionRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, action_id: UUID) -> GoalAction | None:
        model = await self._session.get(GoalActionModel, action_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def save(self, action: GoalAction) -> GoalAction:
        model = await self._session.get(GoalActionModel, action.id)
        if model is None:
            model = GoalActionModel(id=action.id, user_id=action.user_id)
            self._session.add(model)
        model.goal_id = action.goal_id
        model.title = action.title
        model.kind = str(action.kind)
        model.done = action.done
        model.position = action.position
        model.updated_at = action.updated_at
        model.deleted_at = action.deleted_at
        model.server_updated_at = action.server_updated_at
        await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[GoalAction]:
        stmt = select(GoalActionModel).where(GoalActionModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(GoalActionModel.server_updated_at > since)
        stmt = stmt.order_by(GoalActionModel.server_updated_at, GoalActionModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
