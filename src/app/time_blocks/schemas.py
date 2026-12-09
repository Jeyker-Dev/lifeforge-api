from datetime import date as calendar_date
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, StringConstraints, model_validator

from app.time_blocks.domain import (
    MAX_TIME_BLOCK_TITLE_LENGTH,
    ProtectedBlockKind,
    TimeBlock,
    TimeBlockKind,
)

TimeBlockTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TIME_BLOCK_TITLE_LENGTH),
]


class TimeBlockWrite(BaseModel):
    """Client version of a time block sent on every sync push."""

    date: calendar_date
    start_at: AwareDatetime
    end_at: AwareDatetime
    kind: TimeBlockKind
    goal_id: UUID | None = None
    goal_action_id: UUID | None = None
    protected_kind: ProtectedBlockKind | None = None
    title: TimeBlockTitle
    note: str | None = None
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _validate_invariants(self) -> "TimeBlockWrite":
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        if self.kind is TimeBlockKind.GOAL:
            if self.goal_id is None:
                raise ValueError("goal_id is required when kind is 'goal'")
            if self.protected_kind is not None:
                raise ValueError("protected_kind must be null when kind is 'goal'")
        else:
            if self.protected_kind is None:
                raise ValueError("protected_kind is required when kind is 'protected'")
            if self.goal_id is not None or self.goal_action_id is not None:
                raise ValueError("goal_id and goal_action_id must be null when kind is 'protected'")
        return self


class TimeBlockResponse(BaseModel):
    """Server version of a time block."""

    id: UUID
    date: calendar_date
    start_at: datetime
    end_at: datetime
    kind: TimeBlockKind
    goal_id: UUID | None
    goal_action_id: UUID | None
    protected_kind: ProtectedBlockKind | None
    title: str
    note: str | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, block: TimeBlock) -> "TimeBlockResponse":
        return cls(
            id=block.id,
            date=block.date,
            start_at=block.start_at,
            end_at=block.end_at,
            kind=block.kind,
            goal_id=block.goal_id,
            goal_action_id=block.goal_action_id,
            protected_kind=block.protected_kind,
            title=block.title,
            note=block.note,
            updated_at=block.updated_at,
            deleted_at=block.deleted_at,
            server_updated_at=block.server_updated_at,
        )


class TimeBlockChangesResponse(BaseModel):
    """Time blocks changed after `since`; pass `cursor` as the next `since`."""

    time_blocks: list[TimeBlockResponse]
    cursor: datetime | None
