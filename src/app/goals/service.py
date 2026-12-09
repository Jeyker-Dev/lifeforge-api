import math
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid4

from app.clock import Clock
from app.goals.domain import (
    MAX_GOAL_TITLE_LENGTH,
    MAX_METRIC_UNIT_LENGTH,
    AreaLookup,
    Goal,
    GoalCreate,
    GoalEdit,
    GoalPatch,
    GoalRepository,
    GoalStatus,
    should_apply,
)
from app.goals.errors import GoalAreaNotFound, GoalNotFound, InvalidGoalData


def _validate_non_empty(value: str, field_name: str, max_length: int) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_length:
        raise InvalidGoalData(f"{field_name} must be between 1 and {max_length} characters.")
    return cleaned


def _validate_non_negative(value: float, field_name: str) -> float:
    if not math.isfinite(value) or value < 0:
        raise InvalidGoalData(f"{field_name} must be a finite number >= 0.")
    return float(value)


def _validate_positive(value: float, field_name: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise InvalidGoalData(f"{field_name} must be a finite number > 0.")
    return float(value)


@dataclass(frozen=True, slots=True)
class GoalChanges:
    """Goals changed after a cursor and the cursor for the next pull."""

    goals: list[Goal]
    cursor: datetime | None


class GoalService:
    """Sync and server-side use cases for goals (ADR-002)."""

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

    async def list_active(
        self,
        user_id: UUID,
        *,
        area_id: UUID | None = None,
        status: GoalStatus | None = None,
    ) -> list[Goal]:
        """Return non-deleted goals owned by `user_id`, filtered optionally by area or status."""
        return await self._goals.list_active(user_id, area_id=area_id, status=status)

    async def get_active(self, user_id: UUID, goal_id: UUID) -> Goal:
        """Return a non-deleted goal owned by `user_id` or raise `GoalNotFound`."""
        goal = await self._goals.get_active(goal_id=goal_id, user_id=user_id)
        if goal is None:
            raise GoalNotFound(f"Goal {goal_id} not found.")
        return goal

    async def create(self, user_id: UUID, data: GoalCreate) -> Goal:
        """Validate and create a new goal with a server-generated UUID and clock."""
        if not await self._areas.active_exists_for_user(user_id=user_id, area_id=data.area_id):
            raise GoalAreaNotFound(f"Area {data.area_id} not found.")
        title = _validate_non_empty(data.title, "title", MAX_GOAL_TITLE_LENGTH)
        metric_unit = (
            _validate_non_empty(data.metric_unit, "metric_unit", MAX_METRIC_UNIT_LENGTH)
            if data.metric_unit is not None
            else None
        )
        metric_current = (
            _validate_non_negative(data.metric_current, "metric_current")
            if data.metric_current is not None
            else None
        )
        metric_target = (
            _validate_positive(data.metric_target, "metric_target")
            if data.metric_target is not None
            else None
        )
        weekly_hours = _validate_non_negative(data.weekly_hours_target, "weekly_hours_target")
        now = self._clock.now()
        return await self._goals.save(
            Goal(
                id=uuid4(),
                user_id=user_id,
                area_id=data.area_id,
                title=title,
                why=data.why if data.why != "" else None,
                target_date=data.target_date,
                metric_current=metric_current,
                metric_target=metric_target,
                metric_unit=metric_unit,
                weekly_hours_target=weekly_hours,
                status=GoalStatus.ACTIVE,
                updated_at=now,
                deleted_at=None,
                server_updated_at=now,
            )
        )

    async def update(self, user_id: UUID, goal_id: UUID, patch: GoalPatch) -> Goal:
        """Partially update an active goal owned by `user_id`, keeping omitted fields."""
        existing = await self.get_active(user_id, goal_id)
        return await self._apply_patch(user_id, existing, patch)

    async def _apply_patch(self, user_id: UUID, existing: Goal, patch: GoalPatch) -> Goal:
        area_id = existing.area_id
        if patch.area_id is not None:
            if not await self._areas.active_exists_for_user(user_id=user_id, area_id=patch.area_id):
                raise GoalAreaNotFound(f"Area {patch.area_id} not found.")
            area_id = patch.area_id

        title = (
            _validate_non_empty(patch.title, "title", MAX_GOAL_TITLE_LENGTH)
            if patch.title is not None
            else existing.title
        )
        why = existing.why if patch.why is None else (patch.why or None)
        target_date = existing.target_date if patch.target_date is None else patch.target_date
        metric_current = (
            _validate_non_negative(patch.metric_current, "metric_current")
            if patch.metric_current is not None
            else existing.metric_current
        )
        metric_target = (
            _validate_positive(patch.metric_target, "metric_target")
            if patch.metric_target is not None
            else existing.metric_target
        )
        metric_unit = (
            _validate_non_empty(patch.metric_unit, "metric_unit", MAX_METRIC_UNIT_LENGTH)
            if patch.metric_unit is not None
            else existing.metric_unit
        )
        weekly_hours = (
            _validate_non_negative(patch.weekly_hours_target, "weekly_hours_target")
            if patch.weekly_hours_target is not None
            else existing.weekly_hours_target
        )
        now = self._clock.now()
        return await self._goals.save(
            replace(
                existing,
                area_id=area_id,
                title=title,
                why=why,
                target_date=target_date,
                metric_current=metric_current,
                metric_target=metric_target,
                metric_unit=metric_unit,
                weekly_hours_target=weekly_hours,
                updated_at=now,
                server_updated_at=now,
            )
        )

    async def record_progress(self, user_id: UUID, goal_id: UUID, metric_current: float) -> Goal:
        """Update only `metric_current` on an active goal and stamp server time."""
        existing = await self.get_active(user_id, goal_id)
        if existing.metric_target is None or existing.metric_unit is None:
            raise InvalidGoalData("Cannot record progress on a goal without a metric.")
        return await self._apply_patch(user_id, existing, GoalPatch(metric_current=metric_current))

    async def set_status(self, user_id: UUID, goal_id: UUID, status: GoalStatus) -> Goal:
        """Set a goal's status (`active` or `completed`) and stamp server time."""
        existing = await self.get_active(user_id, goal_id)
        now = self._clock.now()
        return await self._goals.save(
            replace(existing, status=status, updated_at=now, server_updated_at=now)
        )

    async def soft_delete(self, user_id: UUID, goal_id: UUID) -> Goal:
        """Soft-delete an active goal owned by `user_id` with the server clock."""
        existing = await self.get_active(user_id, goal_id)
        now = self._clock.now()
        return await self._goals.save(
            replace(existing, updated_at=now, deleted_at=now, server_updated_at=now)
        )

    async def exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        """Return whether `goal_id` exists and belongs to `user_id`."""
        return await self._goals.exists_for_user(goal_id=goal_id, user_id=user_id)

    async def active_exists_for_user(self, user_id: UUID, goal_id: UUID) -> bool:
        """Return whether `goal_id` is non-deleted and belongs to `user_id`."""
        return await self._goals.get_active(goal_id=goal_id, user_id=user_id) is not None

    async def changes_since(self, user_id: UUID, since: datetime | None) -> GoalChanges:
        """Return goals stored after `since`, deleted ones included."""
        goals = await self._goals.changed_since(user_id, since)
        cursor = goals[-1].server_updated_at if goals else since
        return GoalChanges(goals=goals, cursor=cursor)
