from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.areas.api import get_area_service
from app.areas.service import AreaService
from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.goals.domain import GoalEdit
from app.goals.errors import GoalAreaNotFound, GoalNotFound
from app.goals.repository import SqlAlchemyGoalRepository
from app.goals.schemas import GoalChangesResponse, GoalResponse, GoalWrite
from app.goals.service import GoalService
from app.users.domain import User

router = APIRouter(prefix="/goals", tags=["goals"])


def get_goal_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    area_service: Annotated[AreaService, Depends(get_area_service)],
) -> GoalService:
    clock: Clock = request.app.state.clock
    return GoalService(goals=SqlAlchemyGoalRepository(session), areas=area_service, clock=clock)


@router.get("", response_model=GoalChangesResponse)
async def list_goal_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoalService, Depends(get_goal_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> GoalChangesResponse:
    """Return goals changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return GoalChangesResponse(
        goals=[GoalResponse.from_domain(goal) for goal in changes.goals],
        cursor=changes.cursor,
    )


@router.put("/{goal_id}", response_model=GoalResponse)
async def upsert_goal(
    goal_id: UUID,
    payload: GoalWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalResponse:
    """Create or update a goal; the newest `updated_at` wins."""
    try:
        goal = await service.upsert(
            current_user.id,
            goal_id,
            GoalEdit(
                area_id=payload.area_id,
                title=payload.title,
                why=payload.why,
                target_date=payload.target_date,
                metric_current=payload.metric_current,
                metric_target=payload.metric_target,
                metric_unit=payload.metric_unit,
                weekly_hours_target=payload.weekly_hours_target,
                status=payload.status,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except GoalNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found") from exc
    except GoalAreaNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Area not found",
        ) from exc
    return GoalResponse.from_domain(goal)
