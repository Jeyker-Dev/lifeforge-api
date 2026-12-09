from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from app.clock import Clock
from app.time_blocks.domain import (
    MAX_TIME_BLOCK_TITLE_LENGTH,
    GoalActionLookup,
    GoalLookup,
    TimeBlock,
    TimeBlockEdit,
    TimeBlockKind,
    TimeBlockRepository,
    TimeBlockSlot,
    should_apply,
)
from app.time_blocks.errors import (
    InvalidTimeBlockData,
    TimeBlockGoalActionMismatch,
    TimeBlockGoalActionNotFound,
    TimeBlockGoalNotFound,
    TimeBlockNotFound,
    TimeBlockOverlap,
)


def _validate_edit(edit: TimeBlockEdit) -> str:
    if edit.end_at <= edit.start_at:
        raise InvalidTimeBlockData("end_at must be after start_at.")
    title = edit.title.strip()
    if not title or len(title) > MAX_TIME_BLOCK_TITLE_LENGTH:
        raise InvalidTimeBlockData(
            f"title must be between 1 and {MAX_TIME_BLOCK_TITLE_LENGTH} characters."
        )
    if edit.kind is TimeBlockKind.GOAL:
        if edit.goal_id is None:
            raise InvalidTimeBlockData("goal_id is required when kind is 'goal'.")
        if edit.protected_kind is not None:
            raise InvalidTimeBlockData("protected_kind must be null when kind is 'goal'.")
    else:
        if edit.protected_kind is None:
            raise InvalidTimeBlockData("protected_kind is required when kind is 'protected'.")
        if edit.goal_id is not None or edit.goal_action_id is not None:
            raise InvalidTimeBlockData(
                "goal_id and goal_action_id must be null when kind is 'protected'."
            )
    return title


@dataclass(frozen=True, slots=True)
class TimeBlockChanges:
    """Time blocks changed after a cursor and the cursor for the next pull."""

    time_blocks: list[TimeBlock]
    cursor: datetime | None


class TimeBlockService:
    """Sync use cases for planned time blocks (ADR-002)."""

    def __init__(
        self,
        blocks: TimeBlockRepository,
        goals: GoalLookup,
        actions: GoalActionLookup,
        clock: Clock,
    ) -> None:
        self._blocks = blocks
        self._goals = goals
        self._actions = actions
        self._clock = clock

    async def _validate_goal_refs(self, user_id: UUID, edit: TimeBlockEdit) -> None:
        if edit.kind is not TimeBlockKind.GOAL or edit.goal_id is None:
            return
        if edit.deleted_at is None:
            goal_ok = await self._goals.active_exists_for_user(
                user_id=user_id, goal_id=edit.goal_id
            )
        else:
            goal_ok = await self._goals.exists_for_user(user_id=user_id, goal_id=edit.goal_id)
        if not goal_ok:
            raise TimeBlockGoalNotFound(f"Goal {edit.goal_id} not found.")
        if edit.goal_action_id is None:
            return
        action_goal_id = await self._actions.get_goal_id_for_user(
            user_id=user_id, action_id=edit.goal_action_id
        )
        if action_goal_id is None:
            raise TimeBlockGoalActionNotFound(f"Goal action {edit.goal_action_id} not found.")
        if action_goal_id != edit.goal_id:
            raise TimeBlockGoalActionMismatch(
                f"Goal action {edit.goal_action_id} does not belong to goal {edit.goal_id}."
            )

    async def upsert(self, user_id: UUID, block_id: UUID, edit: TimeBlockEdit) -> TimeBlock:
        """Store the client edit if it is newer and valid; return the winning version."""
        existing = await self._blocks.get(block_id)
        if existing is not None and existing.user_id != user_id:
            raise TimeBlockNotFound(f"Time block {block_id} not found.")
        title = _validate_edit(edit)
        if existing is not None and not should_apply(existing, edit.updated_at):
            return existing
        await self._validate_goal_refs(user_id, edit)
        if edit.deleted_at is None:
            slot = TimeBlockSlot(date=edit.date, start_at=edit.start_at, end_at=edit.end_at)
            if await self._blocks.has_overlap(user_id, slot, exclude_block_id=block_id):
                raise TimeBlockOverlap("Time block overlaps with an existing block.")
        return await self._blocks.save(
            TimeBlock(
                id=block_id,
                user_id=user_id,
                date=edit.date,
                start_at=edit.start_at,
                end_at=edit.end_at,
                kind=edit.kind,
                goal_id=edit.goal_id,
                goal_action_id=edit.goal_action_id,
                protected_kind=edit.protected_kind,
                title=title,
                note=edit.note,
                updated_at=edit.updated_at,
                deleted_at=edit.deleted_at,
                server_updated_at=self._clock.now(),
            )
        )

    async def soft_delete_future_for_goal(
        self,
        user_id: UUID,
        goal_id: UUID,
        deleted_at: datetime,
    ) -> list[TimeBlock]:
        """Soft-delete active future blocks (`start_at > deleted_at`) of `goal_id`."""
        future = await self._blocks.list_future_for_goal(
            goal_id=goal_id, user_id=user_id, after=deleted_at
        )
        if not future:
            return []
        deleted = [
            replace(
                block,
                updated_at=deleted_at,
                deleted_at=deleted_at,
                server_updated_at=deleted_at,
            )
            for block in future
        ]
        return await self._blocks.save_many(deleted)

    async def exists_for_user(self, user_id: UUID, block_id: UUID) -> bool:
        """Return whether `block_id` exists and belongs to `user_id`."""
        return await self._blocks.exists_for_user(block_id=block_id, user_id=user_id)

    async def changes_since(self, user_id: UUID, since: datetime | None) -> TimeBlockChanges:
        """Return time blocks stored after `since`, deleted ones included."""
        blocks = await self._blocks.changed_since(user_id, since)
        cursor = blocks[-1].server_updated_at if blocks else since
        return TimeBlockChanges(time_blocks=blocks, cursor=cursor)
