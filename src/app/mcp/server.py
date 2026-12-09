from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from mcp.server.auth.provider import TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AnyHttpUrl

from app.areas.domain import Area
from app.areas.errors import AreaNotFound
from app.areas.service import AreaService
from app.errors import BusinessRuleError
from app.goal_actions.domain import GoalAction, GoalActionKind
from app.goal_actions.errors import ActionGoalNotFound, GoalActionNotFound
from app.goal_actions.service import GoalActionService
from app.goals.domain import Goal, GoalCreate, GoalPatch, GoalStatus
from app.goals.errors import GoalAreaNotFound, GoalNotFound
from app.goals.service import GoalService
from app.mcp.auth import get_authenticated_user_id
from app.time_blocks.service import TimeBlockService


@dataclass(frozen=True, slots=True)
class McpServices:
    """Domain services scoped to a single MCP tool execution unit of work."""

    areas: AreaService
    goals: GoalService
    actions: GoalActionService
    blocks: TimeBlockService
    atomic: Callable[[], AbstractAsyncContextManager[None]]


def _require_deleted_at(value: datetime | None, entity: str) -> datetime:
    if value is None:
        raise RuntimeError(f"Soft-deleted {entity} is missing deleted_at timestamp")
    return value


ServicesScopeFactory = Callable[[], AbstractAsyncContextManager[McpServices]]


def _serialize_area(area: Area) -> dict[str, Any]:
    return {
        "id": str(area.id),
        "name": area.name,
        "color": area.color,
        "position": area.position,
        "updated_at": area.updated_at.isoformat(),
    }


def _serialize_goal(goal: Goal) -> dict[str, Any]:
    return {
        "id": str(goal.id),
        "area_id": str(goal.area_id),
        "title": goal.title,
        "why": goal.why,
        "target_date": goal.target_date.isoformat() if goal.target_date is not None else None,
        "metric_current": goal.metric_current,
        "metric_target": goal.metric_target,
        "metric_unit": goal.metric_unit,
        "weekly_hours_target": goal.weekly_hours_target,
        "status": str(goal.status),
        "updated_at": goal.updated_at.isoformat(),
    }


def _serialize_action(action: GoalAction) -> dict[str, Any]:
    return {
        "id": str(action.id),
        "goal_id": str(action.goal_id),
        "title": action.title,
        "kind": str(action.kind),
        "done": action.done,
        "position": action.position,
        "updated_at": action.updated_at.isoformat(),
    }


def _translate_business_error(exc: BusinessRuleError) -> ToolError:
    if isinstance(exc, AreaNotFound | GoalAreaNotFound):
        return ToolError("Area not found")
    if isinstance(exc, GoalNotFound | ActionGoalNotFound):
        return ToolError("Goal not found")
    if isinstance(exc, GoalActionNotFound):
        return ToolError("Goal action not found")
    return ToolError(str(exc))


@asynccontextmanager
async def _run_in_scope(services_scope: ServicesScopeFactory) -> AsyncIterator[McpServices]:
    async with services_scope() as services:
        yield services


async def _execute_tool[T](
    services_scope: ServicesScopeFactory,
    fn: Callable[[UUID, McpServices], Awaitable[T]],
) -> T:
    user_id = get_authenticated_user_id()
    try:
        async with _run_in_scope(services_scope) as services:
            return await fn(user_id, services)
    except BusinessRuleError as exc:
        raise _translate_business_error(exc) from exc


_AREA_PALETTE_HINT = (
    "Suggested palette: Salud #E07A5F, Carrera #D4A373, Finanzas #81B29A, "
    "Relaciones #D98C9B, Ocio #A88BD9 (any #RRGGBB hex color is accepted)."
)


def _register_area_tools(mcp: MCPServer, services_scope: ServicesScopeFactory) -> None:
    @mcp.tool(description="List the authenticated user's active life areas ordered by position.")
    async def list_areas() -> dict[str, Any]:
        return await _execute_tool(
            services_scope,
            lambda uid, svc: _list_areas_impl(uid, svc),
        )

    @mcp.tool(description=f"Create a new active life area appended last. {_AREA_PALETTE_HINT}")
    async def create_area(name: str, color: str) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            area = await services.areas.create(user_id, name=name, color=color)
            return _serialize_area(area)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(
        description=(
            "Partially update an active life area (name and/or color); omitted fields keep their "
            f"existing values. {_AREA_PALETTE_HINT}"
        )
    )
    async def update_area(
        area_id: UUID,
        name: str | None = None,
        color: str | None = None,
    ) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            area = await services.areas.update(user_id, area_id, name=name, color=color)
            return _serialize_area(area)

        return await _execute_tool(services_scope, _run)


async def _list_areas_impl(user_id: UUID, services: McpServices) -> dict[str, Any]:
    areas = await services.areas.list_active(user_id)
    return {"areas": [_serialize_area(area) for area in areas]}


def _register_goal_read_tools(mcp: MCPServer, services_scope: ServicesScopeFactory) -> None:
    @mcp.tool(
        description=(
            "List the authenticated user's active goals, optionally filtered by area_id or status."
        )
    )
    async def list_goals(
        area_id: UUID | None = None,
        status: GoalStatus | None = None,
    ) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goals = await services.goals.list_active(user_id, area_id=area_id, status=status)
            return {"goals": [_serialize_goal(goal) for goal in goals]}

        return await _execute_tool(services_scope, _run)

    @mcp.tool(description="Get a single active goal and its active actions ordered by position.")
    async def get_goal(goal_id: UUID) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goal = await services.goals.get_active(user_id, goal_id)
            actions = await services.actions.list_for_goal(user_id, goal_id)
            return {
                **_serialize_goal(goal),
                "actions": [_serialize_action(action) for action in actions],
            }

        return await _execute_tool(services_scope, _run)


def _register_goal_mutation_tools(mcp: MCPServer, services_scope: ServicesScopeFactory) -> None:
    @mcp.tool(
        description=(
            "Create a new active goal inside one of the user's life areas. "
            "Metric fields (metric_current, metric_target, metric_unit) are optional."
        )
    )
    async def create_goal(  # noqa: PLR0913
        area_id: UUID,
        title: str,
        weekly_hours_target: float,
        why: str | None = None,
        target_date: date | None = None,
        metric_current: float | None = None,
        metric_target: float | None = None,
        metric_unit: str | None = None,
    ) -> dict[str, Any]:
        payload = GoalCreate(
            area_id=area_id,
            title=title,
            why=why,
            target_date=target_date,
            metric_current=metric_current,
            metric_target=metric_target,
            metric_unit=metric_unit,
            weekly_hours_target=weekly_hours_target,
        )

        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goal = await services.goals.create(user_id, payload)
            return _serialize_goal(goal)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(
        description=(
            "Partially update an active goal; omitted fields keep their existing values. "
            "Metric fields are optional."
        )
    )
    async def update_goal(  # noqa: PLR0913
        goal_id: UUID,
        area_id: UUID | None = None,
        title: str | None = None,
        why: str | None = None,
        target_date: date | None = None,
        metric_current: float | None = None,
        metric_target: float | None = None,
        metric_unit: str | None = None,
        weekly_hours_target: float | None = None,
    ) -> dict[str, Any]:
        patch = GoalPatch(
            area_id=area_id,
            title=title,
            why=why,
            target_date=target_date,
            metric_current=metric_current,
            metric_target=metric_target,
            metric_unit=metric_unit,
            weekly_hours_target=weekly_hours_target,
        )

        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goal = await services.goals.update(user_id, goal_id, patch)
            return _serialize_goal(goal)

        return await _execute_tool(services_scope, _run)


def _register_goal_lifecycle_tools(mcp: MCPServer, services_scope: ServicesScopeFactory) -> None:
    @mcp.tool(
        description=(
            "Record current metric progress on an active goal (rejects goals without a metric)."
        )
    )
    async def record_progress(goal_id: UUID, metric_current: float) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goal = await services.goals.record_progress(user_id, goal_id, metric_current)
            return _serialize_goal(goal)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(description="Set a goal's status to active or completed.")
    async def set_goal_status(goal_id: UUID, status: GoalStatus) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            goal = await services.goals.set_status(user_id, goal_id, status)
            return _serialize_goal(goal)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(
        description="Soft-delete a goal, all of its active actions, and its future time blocks."
    )
    async def delete_goal(goal_id: UUID) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            async with services.atomic():
                deleted_goal = await services.goals.soft_delete(user_id, goal_id)
                deleted_at = _require_deleted_at(deleted_goal.deleted_at, "goal")
                deleted_actions = await services.actions.soft_delete_for_goal(
                    user_id, goal_id, deleted_at
                )
                deleted_blocks = await services.blocks.soft_delete_future_for_goal(
                    user_id, goal_id, deleted_at
                )
            return {
                "id": str(deleted_goal.id),
                "deleted_at": deleted_at.isoformat(),
                "updated_at": deleted_goal.updated_at.isoformat(),
                "deleted_actions_count": len(deleted_actions),
                "deleted_blocks_count": len(deleted_blocks),
            }

        return await _execute_tool(services_scope, _run)


def _register_action_tools(mcp: MCPServer, services_scope: ServicesScopeFactory) -> None:
    @mcp.tool(description="Append a new task or milestone action to the end of a goal's plan.")
    async def add_action(
        goal_id: UUID,
        title: str,
        kind: GoalActionKind,
    ) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            action = await services.actions.add(user_id, goal_id, title, kind)
            return _serialize_action(action)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(
        description=(
            "Partially update an active goal action; omitted fields keep their existing values."
        )
    )
    async def update_action(
        action_id: UUID,
        title: str | None = None,
        kind: GoalActionKind | None = None,
        done: bool | None = None,  # noqa: FBT001
    ) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            action = await services.actions.update(
                user_id, action_id, title=title, kind=kind, done=done
            )
            return _serialize_action(action)

        return await _execute_tool(services_scope, _run)

    @mcp.tool(description="Reorder all active actions of a goal to match ordered_ids.")
    async def reorder_actions(goal_id: UUID, ordered_ids: list[UUID]) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            actions = await services.actions.reorder(user_id, goal_id, ordered_ids)
            return {
                "goal_id": str(goal_id),
                "actions": [_serialize_action(action) for action in actions],
            }

        return await _execute_tool(services_scope, _run)

    @mcp.tool(description="Soft-delete an active goal action.")
    async def delete_action(action_id: UUID) -> dict[str, Any]:
        async def _run(user_id: UUID, services: McpServices) -> dict[str, Any]:
            deleted = await services.actions.soft_delete(user_id, action_id)
            deleted_at = _require_deleted_at(deleted.deleted_at, "goal action")
            return {
                "id": str(deleted.id),
                "goal_id": str(deleted.goal_id),
                "deleted_at": deleted_at.isoformat(),
                "updated_at": deleted.updated_at.isoformat(),
            }

        return await _execute_tool(services_scope, _run)


def create_mcp_server(
    *,
    token_verifier: TokenVerifier,
    services_scope: ServicesScopeFactory,
) -> MCPServer[None]:
    """Build the LifeForge MCPServer with personal API token auth and goal tools."""
    mcp = MCPServer(
        name="lifeforge",
        token_verifier=token_verifier,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl("http://localhost:8000"),
            resource_server_url=None,
        ),
    )
    _register_area_tools(mcp, services_scope)
    _register_goal_read_tools(mcp, services_scope)
    _register_goal_mutation_tools(mcp, services_scope)
    _register_goal_lifecycle_tools(mcp, services_scope)
    _register_action_tools(mcp, services_scope)
    return mcp
