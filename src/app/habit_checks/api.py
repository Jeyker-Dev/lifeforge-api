from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.clock import Clock
from app.db import get_session
from app.habit_checks.domain import HabitCheckEdit
from app.habit_checks.errors import (
    HabitCheckAlreadyExists,
    HabitCheckHabitNotFound,
    HabitCheckNotFound,
)
from app.habit_checks.repository import SqlAlchemyHabitCheckRepository
from app.habit_checks.schemas import (
    HabitCheckChangesResponse,
    HabitCheckResponse,
    HabitCheckWrite,
)
from app.habit_checks.service import HabitCheckService
from app.habits.api import get_habit_service
from app.habits.service import HabitService
from app.users.domain import User

router = APIRouter(prefix="/habit-checks", tags=["habit-checks"])


def get_habit_check_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    habit_service: Annotated[HabitService, Depends(get_habit_service)],
) -> HabitCheckService:
    clock: Clock = request.app.state.clock
    return HabitCheckService(
        checks=SqlAlchemyHabitCheckRepository(session),
        habits=habit_service,
        clock=clock,
    )


@router.get("", response_model=HabitCheckChangesResponse)
async def list_habit_check_changes(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[HabitCheckService, Depends(get_habit_check_service)],
    since: Annotated[AwareDatetime | None, Query()] = None,
) -> HabitCheckChangesResponse:
    """Return habit check-ins changed after `since`, deleted ones included."""
    changes = await service.changes_since(current_user.id, since)
    return HabitCheckChangesResponse(
        habit_checks=[HabitCheckResponse.from_domain(check) for check in changes.habit_checks],
        cursor=changes.cursor,
    )


@router.put("/{check_id}", response_model=HabitCheckResponse)
async def upsert_habit_check(
    check_id: UUID,
    payload: HabitCheckWrite,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[HabitCheckService, Depends(get_habit_check_service)],
) -> HabitCheckResponse:
    """Create or update a habit check-in; the newest `updated_at` wins."""
    try:
        check = await service.upsert(
            current_user.id,
            check_id,
            HabitCheckEdit(
                habit_id=payload.habit_id,
                date=payload.date,
                updated_at=payload.updated_at,
                deleted_at=payload.deleted_at,
            ),
        )
    except HabitCheckNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Habit check not found"
        ) from exc
    except HabitCheckHabitNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Habit not found",
        ) from exc
    except HabitCheckAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Habit check already exists for this date",
        ) from exc
    return HabitCheckResponse.from_domain(check)
