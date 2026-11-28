from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid4

from app.clock import Clock
from app.goal_actions.domain import (
    MAX_ACTION_TITLE_LENGTH,
    GoalAction,
    GoalActionEdit,
    GoalActionKind,
    GoalActionRepository,
    GoalLookup,
    should_apply,
)
from app.goal_actions.errors import (
    ActionGoalNotFound,
    GoalActionNotFound,
    InvalidGoalActionData,
)


def _validate_title(title: str) -> str:
    cleaned = title.strip()
    if not cleaned or len(cleaned) > MAX_ACTION_TITLE_LENGTH:
        raise InvalidGoalActionData(
            f"title must be between 1 and {MAX_ACTION_TITLE_LENGTH} characters."
        )
    return cleaned


@dataclass(frozen=True, slots=True)
class GoalActionChanges:
    """Goal actions changed after a cursor and the cursor for the next pull."""

    goal_actions: list[GoalAction]
    cursor: datetime | None


class GoalActionService:
    """Sync and server-side use cases for goal actions (ADR-002)."""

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

    async def list_for_goal(self, user_id: UUID, goal_id: UUID) -> list[GoalAction]:
        """Return active actions for a goal owned by `user_id`, ordered by position."""
        return await self._actions.list_for_goal(goal_id=goal_id, user_id=user_id)

    async def add(
        self,
        user_id: UUID,
        goal_id: UUID,
        title: str,
        kind: GoalActionKind,
    ) -> GoalAction:
        """Append a new action to the end of an active goal's action plan."""
        if not await self._goals.active_exists_for_user(user_id=user_id, goal_id=goal_id):
            raise ActionGoalNotFound(f"Goal {goal_id} not found.")
        cleaned_title = _validate_title(title)
        existing = await self._actions.list_for_goal(goal_id=goal_id, user_id=user_id)
        next_position = max((action.position for action in existing), default=-1) + 1
        now = self._clock.now()
        return await self._actions.save(
            GoalAction(
                id=uuid4(),
                user_id=user_id,
                goal_id=goal_id,
                title=cleaned_title,
                kind=kind,
                done=False,
                position=next_position,
                updated_at=now,
                deleted_at=None,
                server_updated_at=now,
            )
        )

    async def update(
        self,
        user_id: UUID,
        action_id: UUID,
        *,
        title: str | None = None,
        kind: GoalActionKind | None = None,
        done: bool | None = None,
    ) -> GoalAction:
        """Partially update an active action owned by `user_id`."""
        existing = await self._actions.get_active(action_id=action_id, user_id=user_id)
        if existing is None:
            raise GoalActionNotFound(f"Goal action {action_id} not found.")
        if not await self._goals.active_exists_for_user(user_id=user_id, goal_id=existing.goal_id):
            raise ActionGoalNotFound(f"Goal {existing.goal_id} not found.")
        new_title = _validate_title(title) if title is not None else existing.title
        new_kind = kind if kind is not None else existing.kind
        new_done = done if done is not None else existing.done
        now = self._clock.now()
        return await self._actions.save(
            replace(
                existing,
                title=new_title,
                kind=new_kind,
                done=new_done,
                updated_at=now,
                server_updated_at=now,
            )
        )

    async def reorder(
        self,
        user_id: UUID,
        goal_id: UUID,
        ordered_ids: list[UUID],
    ) -> list[GoalAction]:
        """Reorder all active actions of a goal according to `ordered_ids`."""
        if not await self._goals.active_exists_for_user(user_id=user_id, goal_id=goal_id):
            raise ActionGoalNotFound(f"Goal {goal_id} not found.")
        active = await self._actions.list_for_goal(goal_id=goal_id, user_id=user_id)
        by_id = {action.id: action for action in active}
        if len(ordered_ids) != len(set(ordered_ids)) or set(ordered_ids) != set(by_id):
            raise InvalidGoalActionData(
                "ordered_ids must contain each active action ID of the goal exactly once."
            )

        now = self._clock.now()
        changed: list[GoalAction] = []
        result: list[GoalAction] = []
        for position, action_id in enumerate(ordered_ids):
            current = by_id[action_id]
            if current.position != position:
                updated = replace(
                    current,
                    position=position,
                    updated_at=now,
                    server_updated_at=now,
                )
                changed.append(updated)
                result.append(updated)
            else:
                result.append(current)

        if changed:
            await self._actions.save_many(changed)
        return result

    async def soft_delete(self, user_id: UUID, action_id: UUID) -> GoalAction:
        """Soft-delete an active action owned by `user_id`."""
        existing = await self._actions.get_active(action_id=action_id, user_id=user_id)
        if existing is None:
            raise GoalActionNotFound(f"Goal action {action_id} not found.")
        now = self._clock.now()
        return await self._actions.save(
            replace(existing, updated_at=now, deleted_at=now, server_updated_at=now)
        )

    async def soft_delete_for_goal(
        self,
        user_id: UUID,
        goal_id: UUID,
        deleted_at: datetime,
    ) -> list[GoalAction]:
        """Soft-delete all active actions belonging to `goal_id` with `deleted_at`."""
        active = await self._actions.list_for_goal(goal_id=goal_id, user_id=user_id)
        if not active:
            return []
        deleted = [
            replace(
                action,
                updated_at=deleted_at,
                deleted_at=deleted_at,
                server_updated_at=deleted_at,
            )
            for action in active
        ]
        return await self._actions.save_many(deleted)

    async def get_goal_id_for_user(self, user_id: UUID, action_id: UUID) -> UUID | None:
        """Return the owning goal ID if `action_id` belongs to `user_id`, else `None`."""
        return await self._actions.get_goal_id_for_user(action_id=action_id, user_id=user_id)

    async def changes_since(self, user_id: UUID, since: datetime | None) -> GoalActionChanges:
        """Return goal actions stored after `since`, deleted ones included."""
        actions = await self._actions.changed_since(user_id, since)
        cursor = actions[-1].server_updated_at if actions else since
        return GoalActionChanges(goal_actions=actions, cursor=cursor)
