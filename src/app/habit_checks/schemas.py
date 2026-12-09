from datetime import date as calendar_date
from datetime import datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel

from app.habit_checks.domain import HabitCheck


class HabitCheckWrite(BaseModel):
    """Client version of a habit check-in sent on every sync push."""

    habit_id: UUID
    date: calendar_date
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None


class HabitCheckResponse(BaseModel):
    """Server version of a habit check-in."""

    id: UUID
    habit_id: UUID
    date: calendar_date
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, check: HabitCheck) -> "HabitCheckResponse":
        return cls(
            id=check.id,
            habit_id=check.habit_id,
            date=check.date,
            updated_at=check.updated_at,
            deleted_at=check.deleted_at,
            server_updated_at=check.server_updated_at,
        )


class HabitCheckChangesResponse(BaseModel):
    """Habit check-ins changed after `since`; pass `cursor` as the next `since`."""

    habit_checks: list[HabitCheckResponse]
    cursor: datetime | None
