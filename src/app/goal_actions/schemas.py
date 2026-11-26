from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.goal_actions.domain import MAX_ACTION_TITLE_LENGTH, GoalAction, GoalActionKind

ActionTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ACTION_TITLE_LENGTH)
]


class GoalActionWrite(BaseModel):
    """Client version of a goal action sent on every sync push."""

    goal_id: UUID
    title: ActionTitle
    kind: GoalActionKind
    done: bool = False
    position: int = Field(ge=0)
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None


class GoalActionResponse(BaseModel):
    """Server version of a goal action."""

    id: UUID
    goal_id: UUID
    title: str
    kind: GoalActionKind
    done: bool
    position: int
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, action: GoalAction) -> "GoalActionResponse":
        return cls(
            id=action.id,
            goal_id=action.goal_id,
            title=action.title,
            kind=action.kind,
            done=action.done,
            position=action.position,
            updated_at=action.updated_at,
            deleted_at=action.deleted_at,
            server_updated_at=action.server_updated_at,
        )


class GoalActionChangesResponse(BaseModel):
    """Goal actions changed after `since`; pass `cursor` as the next `since`."""

    goal_actions: list[GoalActionResponse]
    cursor: datetime | None
