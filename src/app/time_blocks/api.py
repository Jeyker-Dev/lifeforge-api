from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.goal_actions.api import get_goal_action_service
from app.goal_actions.service import GoalActionService
from app.goals.api import get_goal_service
from app.goals.service import GoalService
from app.time_blocks.domain import TimeBlockEdit
from app.time_blocks.errors import (
    InvalidTimeBlockData,
    TimeBlockGoalActionMismatch,
    TimeBlockGoalActionNotFound,
    TimeBlockGoalNotFound,
    TimeBlockNotFound,
    TimeBlockOverlap,
)
from app.time_blocks.repository import SqlAlchemyTimeBlockRepository
from app.time_blocks.schemas import (
    TimeBlockChangesResponse,
    TimeBlockResponse,
    TimeBlockWrite,
)
from app.time_blocks.service import TimeBlockService
from app.users.domain import User

router = APIRouter(prefix="/time-blocks", tags=["time-blocks"])


def get_time_block_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
    goal_action_service: Annotated[GoalActionService, Depends(get_goal_action_service)],
) -> TimeBlockService:
    clock: Clock = request.app.state.clock
    return TimeBlockService(
        blocks=SqlAlchemyTimeBlockRepository(session),
        goals=goal_service,
        actions=goal_action_service,
        clock=clock,
    )


@router.get("", response_model=TimeBlockChangesResponse)
async def list_time_block_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[TimeBlockService, Depends(get_time_block_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> TimeBlockChangesResponse:
    """Return time blocks changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return TimeBlockChangesResponse(
        time_blocks=[TimeBlockResponse.from_domain(block) for block in changes.time_blocks],
        cursor=changes.cursor,
    )


@router.put("/{block_id}", response_model=TimeBlockResponse)
async def upsert_time_block(
    block_id: UUID,
    payload: TimeBlockWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[TimeBlockService, Depends(get_time_block_service)],
) -> TimeBlockResponse:
    """Create or update a time block; the newest `updated_at` wins."""
    try:
        block = await service.upsert(
            current_user.id,
            block_id,
            TimeBlockEdit(
                date=payload.date,
                start_at=payload.start_at,
                end_at=payload.end_at,
                kind=payload.kind,
                goal_id=payload.goal_id,
                goal_action_id=payload.goal_action_id,
                protected_kind=payload.protected_kind,
                title=payload.title,
                note=payload.note,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except TimeBlockNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Time block not found"
        ) from exc
    except TimeBlockGoalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal not found",
        ) from exc
    except TimeBlockGoalActionNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal action not found",
        ) from exc
    except TimeBlockGoalActionMismatch as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal action does not belong to goal",
        ) from exc
    except InvalidTimeBlockData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except TimeBlockOverlap as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Time block overlaps with an existing block",
        ) from exc
    return TimeBlockResponse.from_domain(block)
