from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.goals.domain import (
    MAX_GOAL_TITLE_LENGTH,
    MAX_METRIC_UNIT_LENGTH,
    Goal,
    GoalStatus,
)

GoalTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_GOAL_TITLE_LENGTH)
]
MetricUnit = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_METRIC_UNIT_LENGTH)
]


class GoalWrite(BaseModel):
    """Client version of a goal sent on every sync push."""

    area_id: UUID
    title: GoalTitle
    why: str | None = None
    target_date: date | None = None
    metric_current: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    metric_target: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    metric_unit: MetricUnit | None = None
    weekly_hours_target: float = Field(ge=0, allow_inf_nan=False)
    status: GoalStatus
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None


class GoalResponse(BaseModel):
    """Server version of a goal."""

    id: UUID
    area_id: UUID
    title: str
    why: str | None
    target_date: date | None
    metric_current: float | None
    metric_target: float | None
    metric_unit: str | None
    weekly_hours_target: float
    status: GoalStatus
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, goal: Goal) -> "GoalResponse":
        return cls(
            id=goal.id,
            area_id=goal.area_id,
            title=goal.title,
            why=goal.why,
            target_date=goal.target_date,
            metric_current=goal.metric_current,
            metric_target=goal.metric_target,
            metric_unit=goal.metric_unit,
            weekly_hours_target=goal.weekly_hours_target,
            status=goal.status,
            updated_at=goal.updated_at,
            deleted_at=goal.deleted_at,
            server_updated_at=goal.server_updated_at,
        )


class GoalChangesResponse(BaseModel):
    """Goals changed after `since`; pass `cursor` as the next `since`."""

    goals: list[GoalResponse]
    cursor: datetime | None
