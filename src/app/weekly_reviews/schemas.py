from datetime import date as calendar_date
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.weekly_reviews.domain import MAX_LESSON_LENGTH, NeglectedArea, WeeklyReview

NeglectReason = Literal["no_time", "forgot", "unrealistic_plan", "other"]
Lesson = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_LESSON_LENGTH)]


class NeglectedAreaSchema(BaseModel):
    """Reason the user gave for falling short in one area."""

    area_id: UUID
    reason: NeglectReason


class WeeklyReviewWrite(BaseModel):
    """Client version of a weekly review sent on every sync push."""

    week_start: calendar_date
    neglected_areas: list[NeglectedAreaSchema] = Field(default_factory=list)
    lesson: Lesson | None = None
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None

    @field_validator("week_start")
    @classmethod
    def _monday_only(cls, value: calendar_date) -> calendar_date:
        if value.weekday() != 0:
            raise ValueError("week_start must be a Monday.")
        return value

    @model_validator(mode="after")
    def _unique_areas(self) -> "WeeklyReviewWrite":
        area_ids = [item.area_id for item in self.neglected_areas]
        if len(area_ids) != len(set(area_ids)):
            raise ValueError("neglected_areas must not repeat an area.")
        return self

    def neglected_areas_domain(self) -> tuple[NeglectedArea, ...]:
        return tuple(NeglectedArea(item.area_id, item.reason) for item in self.neglected_areas)


class WeeklyReviewResponse(BaseModel):
    """Server version of a weekly review."""

    id: UUID
    week_start: calendar_date
    neglected_areas: list[NeglectedAreaSchema]
    lesson: str | None
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, review: WeeklyReview) -> "WeeklyReviewResponse":
        return cls(
            id=review.id,
            week_start=review.week_start,
            neglected_areas=[
                NeglectedAreaSchema(area_id=item.area_id, reason=item.reason)
                for item in review.neglected_areas
            ],
            lesson=review.lesson,
            updated_at=review.updated_at,
            deleted_at=review.deleted_at,
            server_updated_at=review.server_updated_at,
        )


class WeeklyReviewChangesResponse(BaseModel):
    """Weekly reviews changed after `since`; pass `cursor` as the next `since`."""

    weekly_reviews: list[WeeklyReviewResponse]
    cursor: datetime | None
