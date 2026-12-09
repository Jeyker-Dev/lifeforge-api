from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.habit_checks.domain import (
    HabitCheck,
    HabitCheckEdit,
    HabitCheckRepository,
    HabitLookup,
    should_apply,
)
from app.habit_checks.errors import (
    HabitCheckAlreadyExists,
    HabitCheckHabitNotFound,
    HabitCheckNotFound,
)


@dataclass(frozen=True, slots=True)
class HabitCheckChanges:
    """Habit check-ins changed after a cursor and the cursor for the next pull."""

    habit_checks: list[HabitCheck]
    cursor: datetime | None


class HabitCheckService:
    """Sync use cases for habit check-ins (ADR-002)."""

    def __init__(
        self,
        checks: HabitCheckRepository,
        habits: HabitLookup,
        clock: Clock,
    ) -> None:
        self._checks = checks
        self._habits = habits
        self._clock = clock

    async def upsert(self, user_id: UUID, check_id: UUID, edit: HabitCheckEdit) -> HabitCheck:
        """Store the client edit if it is newer and valid; return the winning version."""
        existing = await self._checks.get(check_id)
        if existing is not None and existing.user_id != user_id:
            raise HabitCheckNotFound(f"Habit check {check_id} not found.")
        if not await self._habits.exists_for_user(user_id=user_id, habit_id=edit.habit_id):
            raise HabitCheckHabitNotFound(f"Habit {edit.habit_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        if await self._checks.exists_for_habit_and_date(
            habit_id=edit.habit_id,
            check_date=edit.date,
            exclude_check_id=check_id,
        ):
            raise HabitCheckAlreadyExists(
                f"Habit check already exists for habit {edit.habit_id} on {edit.date}."
            )
        return await self._checks.save(
            HabitCheck(
                id=check_id,
                user_id=user_id,
                habit_id=edit.habit_id,
                date=edit.date,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def changes_since(self, user_id: UUID, since: datetime | None) -> HabitCheckChanges:
        """Return habit check-ins stored after `since`, deleted ones included."""
        checks = await self._checks.changed_since(user_id, since)
        cursor = checks[-1].server_updated_at if checks else since
        return HabitCheckChanges(habit_checks=checks, cursor=cursor)
