from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.sync import should_apply as should_apply

MAX_AREA_NAME_LENGTH = 60
HEX_COLOR_PATTERN = r"^#[0-9A-Fa-f]{6}$"


@dataclass(frozen=True, slots=True)
class Area:
    """A life area (health, career, ...) synced from the mobile app.

    `updated_at` is the client edit time used to resolve conflicts;
    `server_updated_at` is when the server stored it and drives pulls.
    """

    id: UUID
    user_id: UUID
    name: str
    color: str
    position: int
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime


@dataclass(frozen=True, slots=True)
class AreaEdit:
    """The fields a client sends when it creates, edits or deletes an area."""

    name: str
    color: str
    position: int
    updated_at: datetime
    deleted_at: datetime | None


class AreaRepository(Protocol):
    """Persistence port for areas."""

    async def get(self, area_id: UUID) -> Area | None: ...

    async def get_active(self, area_id: UUID, user_id: UUID) -> Area | None: ...

    async def list_active(self, user_id: UUID) -> list[Area]: ...

    async def exists_for_user(self, area_id: UUID, user_id: UUID) -> bool: ...

    async def save(self, area: Area) -> Area: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Area]: ...
