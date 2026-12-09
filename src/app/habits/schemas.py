from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.habits.domain import (
    MAX_HABIT_FREQUENCY,
    MAX_HABIT_TITLE_LENGTH,
    MIN_HABIT_FREQUENCY,
    REMINDER_TIME_PATTERN,
    Habit,
    HabitStatus,
)

HabitTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HABIT_TITLE_LENGTH)
]
ReminderTime = Annotated[str, StringConstraints(pattern=REMINDER_TIME_PATTERN)]


class HabitWrite(BaseModel):
    """Client version of a habit sent on every sync push."""

    goal_id: UUID
    title: HabitTitle
    frequency_per_week: int = Field(ge=MIN_HABIT_FREQUENCY, le=MAX_HABIT_FREQUENCY)
    reminder_time: ReminderTime | None = None
    status: HabitStatus
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None


class HabitResponse(BaseModel):
    """Server version of a habit."""

    id: UUID
    goal_id: UUID
    title: str
    frequency_per_week: int
    reminder_time: str | None
    status: HabitStatus
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, habit: Habit) -> "HabitResponse":
        return cls(
            id=habit.id,
            goal_id=habit.goal_id,
            title=habit.title,
            frequency_per_week=habit.frequency_per_week,
            reminder_time=habit.reminder_time,
            status=habit.status,
            updated_at=habit.updated_at,
            deleted_at=habit.deleted_at,
            server_updated_at=habit.server_updated_at,
        )


class HabitChangesResponse(BaseModel):
    """Habits changed after `since`; pass `cursor` as the next `since`."""

    habits: list[HabitResponse]
    cursor: datetime | None
