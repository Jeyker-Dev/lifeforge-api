from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.goals.api import get_goal_service
from app.goals.service import GoalService
from app.time_blocks.api import get_time_block_service
from app.time_blocks.service import TimeBlockService
from app.time_entries.domain import TimeEntryWriteData
from app.time_entries.errors import (
    InvalidTimeEntryData,
    TimeEntryBlockNotFound,
    TimeEntryGoalNotFound,
    TimeEntryImmutable,
    TimeEntryNotFound,
)
from app.time_entries.repository import SqlAlchemyTimeEntryRepository
from app.time_entries.schemas import (
    TimeEntryChangesResponse,
    TimeEntryResponse,
    TimeEntryWrite,
)
from app.time_entries.service import TimeEntryService
from app.users.domain import User

router = APIRouter(prefix="/time-entries", tags=["time-entries"])


def get_time_entry_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
    time_block_service: Annotated[TimeBlockService, Depends(get_time_block_service)],
) -> TimeEntryService:
    clock: Clock = request.app.state.clock
    return TimeEntryService(
        entries=SqlAlchemyTimeEntryRepository(session),
        goals=goal_service,
        blocks=time_block_service,
        clock=clock,
    )


@router.get("", response_model=TimeEntryChangesResponse)
async def list_time_entry_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[TimeEntryService, Depends(get_time_entry_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> TimeEntryChangesResponse:
    """Return time entries changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return TimeEntryChangesResponse(
        time_entries=[TimeEntryResponse.from_domain(entry) for entry in changes.time_entries],
        cursor=changes.cursor,
    )


@router.put("/{entry_id}", response_model=TimeEntryResponse)
async def upsert_time_entry(
    entry_id: UUID,
    payload: TimeEntryWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[TimeEntryService, Depends(get_time_entry_service)],
) -> TimeEntryResponse:
    """Create an immutable time entry, soft-delete it, or return idempotently."""
    try:
        entry = await service.upsert(
            current_user.id,
            entry_id,
            TimeEntryWriteData(
                started_at=payload.started_at,
                ended_at=payload.ended_at,
                goal_id=payload.goal_id,
                block_id=payload.block_id,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except TimeEntryNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Time entry not found"
        ) from exc
    except TimeEntryGoalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal not found",
        ) from exc
    except TimeEntryBlockNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Time block not found",
        ) from exc
    except InvalidTimeEntryData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except TimeEntryImmutable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Time entries are immutable and can only be soft-deleted",
        ) from exc
    return TimeEntryResponse.from_domain(entry)
