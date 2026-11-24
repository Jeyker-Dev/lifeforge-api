from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.areas.domain import AreaEdit
from app.areas.errors import AreaNotFound
from app.areas.repository import SqlAlchemyAreaRepository
from app.areas.schemas import AreaChangesResponse, AreaResponse, AreaWrite
from app.areas.service import AreaService
from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.users.domain import User

router = APIRouter(prefix="/areas", tags=["areas"])


def get_area_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AreaService:
    clock: Clock = request.app.state.clock
    return AreaService(areas=SqlAlchemyAreaRepository(session), clock=clock)


@router.get("", response_model=AreaChangesResponse)
async def list_area_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AreaService, Depends(get_area_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> AreaChangesResponse:
    """Return areas changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return AreaChangesResponse(
        areas=[AreaResponse.from_domain(area) for area in changes.areas],
        cursor=changes.cursor,
    )


@router.put("/{area_id}", response_model=AreaResponse)
async def upsert_area(
    area_id: UUID,
    payload: AreaWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AreaService, Depends(get_area_service)],
) -> AreaResponse:
    """Create or update an area; the newest `updated_at` wins."""
    try:
        area = await service.upsert(
            current_user.id,
            area_id,
            AreaEdit(
                name=payload.name,
                color=payload.color,
                position=payload.position,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except AreaNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Area not found") from exc
    return AreaResponse.from_domain(area)
