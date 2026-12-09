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
from app.habits.domain import HabitEdit
from app.habits.errors import HabitGoalNotFound, HabitNotFound, InvalidHabitData
from app.habits.repository import SqlAlchemyHabitRepository
from app.habits.schemas import HabitChangesResponse, HabitResponse, HabitWrite
from app.habits.service import HabitService
from app.users.domain import User

router = APIRouter(prefix="/habits", tags=["habits"])


def get_habit_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    goal_service: Annotated[GoalService, Depends(get_goal_service)],
) -> HabitService:
    clock: Clock = request.app.state.clock
    return HabitService(habits=SqlAlchemyHabitRepository(session), goals=goal_service, clock=clock)


@router.get("", response_model=HabitChangesResponse)
async def list_habit_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[HabitService, Depends(get_habit_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> HabitChangesResponse:
    """Return habits changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return HabitChangesResponse(
        habits=[HabitResponse.from_domain(habit) for habit in changes.habits],
        cursor=changes.cursor,
    )


@router.put("/{habit_id}", response_model=HabitResponse)
async def upsert_habit(
    habit_id: UUID,
    payload: HabitWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[HabitService, Depends(get_habit_service)],
) -> HabitResponse:
    """Create or update a habit; the newest `updated_at` wins."""
    try:
        habit = await service.upsert(
            current_user.id,
            habit_id,
            HabitEdit(
                goal_id=payload.goal_id,
                title=payload.title,
                frequency_per_week=payload.frequency_per_week,
                reminder_time=payload.reminder_time,
                status=payload.status,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except HabitNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Habit not found"
        ) from exc
    except HabitGoalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Goal not found",
        ) from exc
    except InvalidHabitData as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return HabitResponse.from_domain(habit)
