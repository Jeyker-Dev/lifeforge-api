from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

from app.areas.domain import HEX_COLOR_PATTERN, MAX_AREA_NAME_LENGTH, Area

AreaName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_AREA_NAME_LENGTH)
]
HexColor = Annotated[str, StringConstraints(pattern=HEX_COLOR_PATTERN)]


class AreaWrite(BaseModel):
    """Client version of an area sent on every sync push."""

    name: AreaName
    color: HexColor
    position: int = Field(ge=0)
    updated_at: AwareDatetime
    deleted_at: AwareDatetime | None = None


class AreaResponse(BaseModel):
    """Server version of an area."""

    id: UUID
    name: str
    color: str
    position: int
    updated_at: datetime
    deleted_at: datetime | None
    server_updated_at: datetime

    @classmethod
    def from_domain(cls, area: Area) -> "AreaResponse":
        return cls(
            id=area.id,
            name=area.name,
            color=area.color,
            position=area.position,
            updated_at=area.updated_at,
            deleted_at=area.deleted_at,
            server_updated_at=area.server_updated_at,
        )


class AreaChangesResponse(BaseModel):
    """Areas changed after `since`; pass `cursor` as the next `since`."""

    areas: list[AreaResponse]
    cursor: datetime | None
