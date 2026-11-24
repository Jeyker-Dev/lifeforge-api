from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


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


def should_apply(existing: Area | None, incoming_updated_at: datetime) -> bool:
    """Last edit wins (ADR-002); ties keep the stored version."""
    return existing is None or incoming_updated_at > existing.updated_at


class AreaRepository(Protocol):
    """Persistence port for areas."""

    async def get(self, area_id: UUID) -> Area | None: ...

    async def save(self, area: Area) -> Area: ...

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Area]: ...
