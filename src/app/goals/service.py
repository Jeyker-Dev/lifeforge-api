from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.goals.domain import AreaLookup, Goal, GoalEdit, GoalRepository, should_apply
from app.goals.errors import GoalAreaNotFound, GoalNotFound


@dataclass(frozen=True, slots=True)
class GoalChanges:
    """Goals changed after a cursor and the cursor for the next pull."""

    goals: list[Goal]
    cursor: datetime | None


class GoalService:
    """Sync use cases for goals (ADR-002)."""

    def __init__(self, goals: GoalRepository, areas: AreaLookup, clock: Clock) -> None:
        self._goals = goals
        self._areas = areas
        self._clock = clock

    async def upsert(self, user_id: UUID, goal_id: UUID, edit: GoalEdit) -> Goal:
        """Store the client edit if it is newer; return the winning version."""
        existing = await self._goals.get(goal_id)
        if existing is not None and existing.user_id != user_id:
            raise GoalNotFound(f"Goal {goal_id} not found.")
        if not await self._areas.exists_for_user(user_id=user_id, area_id=edit.area_id):
            raise GoalAreaNotFound(f"Area {edit.area_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        return await self._goals.save(
            Goal(
                id=goal_id,
                user_id=user_id,
                area_id=edit.area_id,
                title=edit.title,
                why=edit.why,
                target_date=edit.target_date,
                metric_current=edit.metric_current,
                metric_target=edit.metric_target,
                metric_unit=edit.metric_unit,
                weekly_hours_target=edit.weekly_hours_target,
                status=edit.status,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        """Return whether `goal_id` exists and belongs to `user_id`."""
        return await self._goals.exists_for_user(goal_id=goal_id, user_id=user_id)

    async def changes_since(self, user_id: UUID, since: datetime | None) -> GoalChanges:
        """Return goals stored after `since`, deleted ones included."""
        goals = await self._goals.changed_since(user_id, since)
        cursor = goals[-1].server_updated_at if goals else since
        return GoalChanges(goals=goals, cursor=cursor)
