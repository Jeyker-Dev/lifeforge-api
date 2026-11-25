from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.goal_actions.domain import GoalActionEdit
from app.goal_actions.errors import ActionGoalNotFound, GoalActionNotFound
from app.goal_actions.repository import SqlAlchemyGoalActionRepository
from app.goal_actions.schemas import (
    GoalActionChangesResponse,
    GoalActionResponse,
    GoalActionWrite,
)
from app.goal_actions.service import GoalActionService
from app.goals.api import get_goal_service
from app.goals.service import GoalService
from app.users.domain import User

router = APIRouter(prefix="/goal-actions", tags=["goal-actions"])


def get_goal_action_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> GoalActionService:
    clock: Clock = request.app.state.clock
    return GoalActionService(
        actions=SqlAlchemyGoalActionRepository(session), goals=goal_service, clock=clock
    )


@router.get("", response_model=GoalActionChangesResponse)
async def list_goal_action_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoalActionService, Depends(get_goal_action_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> GoalActionChangesResponse:
    """Return goal actions changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return GoalActionChangesResponse(
        goal_actions=[GoalActionResponse.from_domain(action) for action in changes.goal_actions],
        cursor=changes.cursor,
    )


@router.put("/{action_id}", response_model=GoalActionResponse)
async def upsert_goal_action(
    action_id: UUID,
    payload: GoalActionWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[GoalActionService, Depends(get_goal_action_service)],
) -> GoalActionResponse:
    """Create or update a goal action; the newest `updated_at` wins."""
    try:
        action = await service.upsert(
            current_user.id,
            action_id,
            GoalActionEdit(
                goal_id=payload.goal_id,
                title=payload.title,
                kind=payload.kind,
                done=payload.done,
                position=payload.position,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except GoalActionNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Goal action not found"
        ) from exc
    except ActionGoalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal not found",
        ) from exc
    return GoalActionResponse.from_domain(action)
