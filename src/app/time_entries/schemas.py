from datetime import datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, model_validator

from app.time_entries.domain import TimeEntry


class TimeEntryWrite(BaseModel):
    """Client version of a time entry sent on sync push."""

    started_at: AwareDatetime
    ended_at: AwareDatetime
    goal_id: UUID | None = None
    block_id: UUID | None = None
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _validate_range(self) -> "TimeEntryWrite":
        if self.ended_at <= self.started_at:
            raise ValueError("ended_at must be after started_at")
        return self


class TimeEntryResponse(BaseModel):
    """Server version of a time entry."""

    id: UUID
    started_at: datetime
    ended_at: datetime
    goal_id: UUID | None
    block_id: UUID | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, entry: TimeEntry) -> "TimeEntryResponse":
        return cls(
            id=entry.id,
            started_at=entry.started_at,
            ended_at=entry.ended_at,
            goal_id=entry.goal_id,
            block_id=entry.block_id,
            updated_at=entry.updated_at,
            deleted_at=entry.deleted_at,
            server_updated_at=entry.server_updated_at,
        )


class TimeEntryChangesResponse(BaseModel):
    """Time entries changed after `since`; pass `cursor` as the next `since`."""

    time_entries: list[TimeEntryResponse]
    cursor: datetime | None
