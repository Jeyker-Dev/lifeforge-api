from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.areas.domain import Area
from app.areas.models import AreaModel


def _to_domain(model: AreaModel) -> Area:
    return Area(
        id=model.id,
        user_id=model.user_id,
        name=model.name,
        color=model.color,
        position=model.position,
        updated_at=model.updated_at,
        deleted_at=model.deleted_at,
        server_updated_at=model.server_updated_at,
    )


class SqlAlchemyAreaRepository:
    """SQLAlchemy implementation of AreaRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, area_id: UUID) -> Area | None:
        model = await self._session.get(AreaModel, area_id, with_for_update=True)
        return _to_domain(model) if model is not None else None

    async def get_active(self, area_id: UUID, user_id: UUID) -> Area | None:
        stmt = select(AreaModel).where(
            AreaModel.id == area_id,
            AreaModel.user_id == user_id,
            AreaModel.deleted_at.is_(None),
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_domain(model) if model is not None else None

    async def list_active(self, user_id: UUID) -> list[Area]:
        stmt = (
            select(AreaModel)
            .where(AreaModel.user_id == user_id, AreaModel.deleted_at.is_(None))
            .order_by(AreaModel.position, AreaModel.id)
        )
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]

    async def exists_for_user(self, area_id: UUID, user_id: UUID) -> bool:
        stmt = select(AreaModel.id).where(AreaModel.id == area_id, AreaModel.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def save(self, area: Area) -> Area:
        model = await self._session.get(AreaModel, area.id)
        if model is None:
            model = AreaModel(id=area.id, user_id=area.user_id)
            self._session.add(model)
        model.name = area.name
        model.color = area.color
        model.position = area.position
        model.updated_at = area.updated_at
        model.deleted_at = area.deleted_at
        model.server_updated_at = area.server_updated_at
        await self._session.commit()
        return _to_domain(model)

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Area]:
        stmt = select(AreaModel).where(AreaModel.user_id == user_id)
        if since is not None:
            stmt = stmt.where(AreaModel.server_updated_at > since)
        stmt = stmt.order_by(AreaModel.server_updated_at, AreaModel.id)
        result = await self._session.execute(stmt)
        return [_to_domain(model) for model in result.scalars()]
