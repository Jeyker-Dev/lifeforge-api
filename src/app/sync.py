from datetime import datetime
from typing import Protocol


class SyncedEntity(Protocol):
    """Entity versioned by client `updated_at` timestamp."""

    @property
    def updated_at(self) -> datetime: ...


def should_apply(existing: SyncedEntity | None, incoming_updated_at: datetime) -> bool:
    """Last edit wins (ADR-002); ties keep the stored version."""
    return existing is None or incoming_updated_at > existing.updated_at
