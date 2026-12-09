import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.habits.domain import (
    MAX_HABIT_FREQUENCY,
    MAX_HABIT_TITLE_LENGTH,
    MIN_HABIT_FREQUENCY,
    REMINDER_TIME_PATTERN,
    GoalLookup,
    Habit,
    HabitEdit,
    HabitRepository,
    should_apply,
)
from app.habits.errors import HabitGoalNotFound, HabitNotFound, InvalidHabitData

_REMINDER_TIME_RE = re.compile(REMINDER_TIME_PATTERN)


def _validate_edit(edit: HabitEdit) -> str:
    title = edit.title.strip()
    if not title or len(title) > MAX_HABIT_TITLE_LENGTH:
        raise InvalidHabitData(f"title must be between 1 and {MAX_HABIT_TITLE_LENGTH} characters.")
    if not MIN_HABIT_FREQUENCY <= edit.frequency_per_week <= MAX_HABIT_FREQUENCY:
        raise InvalidHabitData(
            f"frequency_per_week must be between {MIN_HABIT_FREQUENCY} and {MAX_HABIT_FREQUENCY}."
        )
    if edit.reminder_time is not None and _REMINDER_TIME_RE.fullmatch(edit.reminder_time) is None:
        raise InvalidHabitData("reminder_time must match HH:mm (24-hour format).")
    return title


@dataclass(frozen=True, slots=True)
class HabitChanges:
    """Habits changed after a cursor and the cursor for the next pull."""

    habits: list[Habit]
    cursor: datetime | None


class HabitService:
    """Sync use cases for habits (ADR-002)."""

    def __init__(self, habits: HabitRepository, goals: GoalLookup, clock: Clock) -> None:
        self._habits = habits
        self._goals = goals
        self._clock = clock

    async def upsert(self, user_id: UUID, habit_id: UUID, edit: HabitEdit) -> Habit:
        """Store the client edit if it is newer and valid; return the winning version."""
        existing = await self._habits.get(habit_id)
        if existing is not None and existing.user_id != user_id:
            raise HabitNotFound(f"Habit {habit_id} not found.")
        title = _validate_edit(edit)
        if not await self._goals.exists_for_user(user_id=user_id, goal_id=edit.goal_id):
            raise HabitGoalNotFound(f"Goal {edit.goal_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        return await self._habits.save(
            Habit(
                id=habit_id,
                user_id=user_id,
                goal_id=edit.goal_id,
                title=title,
                frequency_per_week=edit.frequency_per_week,
                reminder_time=edit.reminder_time,
                status=edit.status,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def exists_for_user(self, user_id: UUID, habit_id: UUID) -> bool:
        """Return whether `habit_id` exists and belongs to `user_id`."""
        return await self._habits.exists_for_user(habit_id=habit_id, user_id=user_id)

    async def changes_since(self, user_id: UUID, since: datetime | None) -> HabitChanges:
        """Return habits stored after `since`, deleted ones included."""
        habits = await self._habits.changed_since(user_id, since)
        cursor = habits[-1].server_updated_at if habits else since
        return HabitChanges(habits=habits, cursor=cursor)
