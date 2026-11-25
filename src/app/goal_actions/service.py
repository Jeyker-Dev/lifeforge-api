from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.goal_actions.domain import (
    GoalAction,
    GoalActionEdit,
    GoalActionRepository,
    GoalLookup,
    should_apply,
)
from app.goal_actions.errors import ActionGoalNotFound, GoalActionNotFound


@dataclass(frozen=True, slots=True)
class GoalActionChanges:
    """Goal actions changed after a cursor and the cursor for the next pull."""

    goal_actions: list[GoalAction]
    cursor: datetime | None


class GoalActionService:
    """Sync use cases for goal actions (ADR-002)."""

    def __init__(self, actions: GoalActionRepository, goals: GoalLookup, clock: Clock) -> None:
        self._actions = actions
        self._goals = goals
        self._clock = clock

    async def upsert(self, user_id: UUID, action_id: UUID, edit: GoalActionEdit) -> GoalAction:
        """Store the client edit if it is newer; return the winning version."""
        existing = await self._actions.get(action_id)
        if existing is not None and existing.user_id != user_id:
            raise GoalActionNotFound(f"Goal action {action_id} not found.")
        if not await self._goals.exists_for_user(user_id=user_id, goal_id=edit.goal_id):
            raise ActionGoalNotFound(f"Goal {edit.goal_id} not found.")
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        return await self._actions.save(
            GoalAction(
                id=action_id,
                user_id=user_id,
                goal_id=edit.goal_id,
                title=edit.title,
                kind=edit.kind,
                done=edit.done,
                position=edit.position,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def changes_since(self, user_id: UUID, since: datetime | None) -> GoalActionChanges:
        """Return goal actions stored after `since`, deleted ones included."""
        actions = await self._actions.changed_since(user_id, since)
        cursor = actions[-1].server_updated_at if actions else since
        return GoalActionChanges(goal_actions=actions, cursor=cursor)
