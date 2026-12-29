import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.routing import Route
from starlette.types import ASGIApp

from app.api_tokens.repository import SqlAlchemyApiTokenRepository
from app.api_tokens.service import ApiTokenService
from app.areas.api import router as areas_router
from app.areas.repository import SqlAlchemyAreaRepository
from app.areas.service import AreaService
from app.auth.api import router as auth_router
from app.auth.errors import InvalidCredentials, InvalidRefreshToken, RefreshTokenReused
from app.auth.passwords import PasswordHasher
from app.clock import Clock, SystemClock
from app.config import DEFAULT_MCP_ALLOWED_HOSTS, Settings, get_settings
from app.db import TransactionScope, create_engine, create_session_factory
from app.goal_actions.api import router as goal_actions_router
from app.goal_actions.repository import SqlAlchemyGoalActionRepository
from app.goal_actions.service import GoalActionService
from app.goals.api import router as goals_router
from app.goals.repository import SqlAlchemyGoalRepository
from app.goals.service import GoalService
from app.habit_checks.api import router as habit_checks_router
from app.habits.api import router as habits_router
from app.health.api import router as health_router
from app.mcp.auth import ApiTokenVerifier, TokenVerificationPort
from app.mcp.server import McpServices, create_mcp_server
from app.time_blocks.api import router as time_blocks_router
from app.time_blocks.repository import SqlAlchemyTimeBlockRepository
from app.time_blocks.service import TimeBlockService
from app.time_entries.api import router as time_entries_router
from app.users.api import router as users_router
from app.users.repository import SqlAlchemyUserRepository
from app.weekly_reviews.api import router as weekly_reviews_router


async def _handle_invalid_credentials(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Incorrect email or password"},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _handle_invalid_refresh_token(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": "Invalid refresh token"},
    )


@asynccontextmanager
async def _run_session_manager(
    session_manager: StreamableHTTPSessionManager,
) -> AsyncIterator[None]:
    """Run MCP session_manager in a dedicated task so enter/exit share one host task."""
    ready = asyncio.Event()
    stop = asyncio.Event()
    startup_error: BaseException | None = None

    async def _runner() -> None:
        nonlocal startup_error
        try:
            async with session_manager.run():
                ready.set()
                await stop.wait()
        except BaseException as exc:
            if not ready.is_set():
                startup_error = exc
                ready.set()
            else:
                raise

    task = asyncio.create_task(_runner())
    await ready.wait()
    if startup_error is not None:
        await task
        raise startup_error
    try:
        yield
    finally:
        stop.set()
        await task


def _register_routes(application: FastAPI, mcp_app: ASGIApp) -> None:
    application.add_exception_handler(InvalidCredentials, _handle_invalid_credentials)
    application.add_exception_handler(InvalidRefreshToken, _handle_invalid_refresh_token)
    application.add_exception_handler(RefreshTokenReused, _handle_invalid_refresh_token)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(areas_router)
    application.include_router(goals_router)
    application.include_router(goal_actions_router)
    application.include_router(time_blocks_router)
    application.include_router(time_entries_router)
    application.include_router(habits_router)
    application.include_router(habit_checks_router)
    application.include_router(weekly_reviews_router)
    application.router.routes.append(
        Route("/mcp", endpoint=mcp_app, methods=["GET", "POST", "DELETE"], include_in_schema=False)
    )


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    initial_hosts = (
        list(settings.mcp_allowed_hosts)
        if settings is not None
        else list(DEFAULT_MCP_ALLOWED_HOSTS)
    )
    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=initial_hosts,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        resolved_settings = settings or get_settings()
        transport_security.allowed_hosts = list(resolved_settings.mcp_allowed_hosts)

        engine = create_engine(resolved_settings.database_url)
        session_factory = create_session_factory(engine)

        application.state.settings = resolved_settings
        application.state.clock = clock or SystemClock()
        application.state.password_hasher = PasswordHasher()
        application.state.engine = engine
        application.state.session_factory = session_factory

        try:
            async with _run_session_manager(mcp_server.session_manager):
                yield
        finally:
            await engine.dispose()

    application = FastAPI(title="LifeForge API", lifespan=lifespan)

    @asynccontextmanager
    async def _verifier_scope() -> AsyncIterator[TokenVerificationPort]:
        session_factory: async_sessionmaker[AsyncSession] = application.state.session_factory
        clock_instance: Clock = application.state.clock
        async with session_factory() as session:
            yield ApiTokenService(
                tokens=SqlAlchemyApiTokenRepository(session),
                users=SqlAlchemyUserRepository(session),
                clock=clock_instance,
            )

    @asynccontextmanager
    async def _services_scope() -> AsyncIterator[McpServices]:
        session_factory: async_sessionmaker[AsyncSession] = application.state.session_factory
        clock_instance: Clock = application.state.clock
        async with session_factory() as session:
            tx = TransactionScope(session)
            area_service = AreaService(
                areas=SqlAlchemyAreaRepository(session),
                clock=clock_instance,
            )
            goal_service = GoalService(
                goals=SqlAlchemyGoalRepository(session, tx=tx),
                areas=area_service,
                clock=clock_instance,
            )
            action_service = GoalActionService(
                actions=SqlAlchemyGoalActionRepository(session, tx=tx),
                goals=goal_service,
                clock=clock_instance,
            )
            block_service = TimeBlockService(
                blocks=SqlAlchemyTimeBlockRepository(session, tx=tx),
                goals=goal_service,
                actions=action_service,
                clock=clock_instance,
            )
            yield McpServices(
                areas=area_service,
                goals=goal_service,
                actions=action_service,
                blocks=block_service,
                atomic=tx.atomic,
            )

    mcp_server = create_mcp_server(
        token_verifier=ApiTokenVerifier(_verifier_scope),
        services_scope=_services_scope,
    )
    mcp_app = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=transport_security,
    )

    _register_routes(application, mcp_app)
    return application


app = create_app()
