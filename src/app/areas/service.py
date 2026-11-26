from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.areas.domain import Area, AreaEdit, AreaRepository, should_apply
from app.areas.errors import AreaNotFound
from app.clock import Clock


@dataclass(frozen=True, slots=True)
class AreaChanges:
    """Areas changed after a cursor and the cursor for the next pull."""

    areas: list[Area]
    cursor: datetime | None


class AreaService:
    """Sync use cases for areas (ADR-002)."""

    def __init__(self, areas: AreaRepository, clock: Clock) -> None:
        self._areas = areas
        self._clock = clock

    async def upsert(self, user_id: UUID, area_id: UUID, edit: AreaEdit) -> Area:
        """Store the client edit if it is newer; return the winning version."""
        existing = await self._areas.get(area_id)
        if existing is not None and existing.user_id != user_id:
            raise AreaNotFound(f"Area {area_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        return await self._areas.save(
            Area(
                id=area_id,
                user_id=user_id,
                name=edit.name,
                color=edit.color,
                position=edit.position,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def list_active(self, user_id: UUID) -> list[Area]:
        """Return non-deleted areas owned by `user_id`, ordered by position."""
        return await self._areas.list_active(user_id)

    async def get_active(self, user_id: UUID, area_id: UUID) -> Area:
        """Return a non-deleted area owned by `user_id` or raise `AreaNotFound`."""
        area = await self._areas.get_active(area_id=area_id, user_id=user_id)
        if area is None:
            raise AreaNotFound(f"Area {area_id} not found.")
        return area

    async def exists_for_user(self, user_id: UUID, area_id: UUID) -> bool:
        """Return whether `area_id` exists and belongs to `user_id`."""
        return await self._areas.exists_for_user(area_id=area_id, user_id=user_id)

    async def active_exists_for_user(self, user_id: UUID, area_id: UUID) -> bool:
        """Return whether `area_id` is non-deleted and belongs to `user_id`."""
        return await self._areas.get_active(area_id=area_id, user_id=user_id) is not None

    async def changes_since(self, user_id: UUID, since: datetime | None) -> AreaChanges:
        """Return areas stored after `since`, deleted ones included."""
        areas = await self._areas.changed_since(user_id, since)
        cursor = areas[-1].server_updated_at if areas else since
        return AreaChanges(areas=areas, cursor=cursor)
