from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import TransactionScope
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


def _apply_fields(model: GoalActionModel, action: GoalAction) -> None:
    model.goal_id = action.goal_id
    model.title = action.title
    model.kind = str(action.kind)
    model.done = action.done
    model.position = action.position
    model.updated_at = action.updated_at
    model.deleted_at = action.deleted_at
    model.server_updated_at = action.server_updated_at


class SqlAlchemyGoalActionRepository:
    """SQLAlchemy implementation of GoalActionRepository."""

    def __init__(self, session: AsyncSession, tx: TransactionScope | None = None) -> None:
        self._session = session
        self._tx = tx

    async def get(self, action_id: UUID) -> GoalAction | None:
        model = await self._session.get(GoalActionModel, action_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def get_active(self, action_id: UUID, user_id: UUID) -> GoalAction | None:
        stmt = select(GoalActionModel).where(
            GoalActionModel.id == action_id,
            GoalActionModel.user_id == user_id,
            GoalActionModel.deleted_at.is_(None),
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_domain(model) if model is not None else None

    async def get_goal_id_for_user(self, action_id: UUID, user_id: UUID) -> UUID | None:
        stmt = select(GoalActionModel.goal_id).where(
            GoalActionModel.id == action_id,
            GoalActionModel.user_id == user_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_goal(self, goal_id: UUID, user_id: UUID) -> list[GoalAction]:
        stmt = (
            select(GoalActionModel)
            .where(
                GoalActionModel.goal_id == goal_id,
                GoalActionModel.user_id == user_id,
                GoalActionModel.deleted_at.is_(None),
            )
            .order_by(GoalActionModel.position, GoalActionModel.id)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def save(self, action: GoalAction) -> GoalAction:
        model = await self._session.get(GoalActionModel, action.id)
        if model is None:
            model = GoalActionModel(id=action.id, user_id=action.user_id)
            self._session.add(model)
        _apply_fields(model, action)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return _to_domain(model)

    async def save_many(self, actions: list[GoalAction]) -> list[GoalAction]:
        if not actions:
            return []
        ids = [action.id for action in actions]
        stmt = select(GoalActionModel).where(GoalActionModel.id.in_(ids))
        result = await self._session.execute(stmt)
        models_by_id = {model.id: model for model in result.scalars()}
        saved_models: list[GoalActionModel] = []
        for action in actions:
            model = models_by_id.get(action.id)
            if model is None:
                model = GoalActionModel(id=action.id, user_id=action.user_id)
                self._session.add(model)
            _apply_fields(model, action)
            saved_models.append(model)
        if self._tx is not None:
            await self._tx.finish_write()
        else:
            await self._session.commit()
        return [_to_domain(model) for model in saved_models]

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[GoalAction]:
        stmt = select(GoalActionModel).where(GoalActionModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(GoalActionModel.server_updated_at > since)
        stmt = stmt.order_by(GoalActionModel.server_updated_at, GoalActionModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
