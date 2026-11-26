import argparse
import asyncio
import sys
from datetime import datetime
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api_tokens.domain import ApiTokenSummary, CreatedApiToken
from app.api_tokens.repository import SqlAlchemyApiTokenRepository
from app.api_tokens.service import ApiTokenService
from app.auth.passwords import PasswordHasher
from app.clock import SystemClock
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.errors import BusinessRuleError
from app.users.domain import User, normalize_email
from app.users.repository import SqlAlchemyUserRepository
from app.users.service import UserService


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manage personal API tokens.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser("create", help="Create a personal API token.")
    create_parser.add_argument("--email", required=True, help="Owner user email address.")
    create_parser.add_argument("--name", required=True, help="Human-readable token label.")

    list_parser = subparsers.add_parser("list", help="List personal API tokens for a user.")
    list_parser.add_argument("--email", required=True, help="Owner user email address.")

    revoke_parser = subparsers.add_parser("revoke", help="Revoke a personal API token.")
    revoke_parser.add_argument("--email", required=True, help="Owner user email address.")
    revoke_parser.add_argument("--id", required=True, dest="token_id", help="Token UUID.")

    return parser.parse_args()


def _build_services(session: AsyncSession) -> tuple[UserService, ApiTokenService]:
    clock = SystemClock()
    users = UserService(
        users=SqlAlchemyUserRepository(session),
        hasher=PasswordHasher(),
        clock=clock,
    )
    tokens = ApiTokenService(
        tokens=SqlAlchemyApiTokenRepository(session),
        users=users,
        clock=clock,
    )
    return users, tokens


async def _find_user(users: UserService, email: str) -> User:
    normalized = normalize_email(email)
    user = await users.get_by_email(normalized)
    if user is None:
        raise ValueError(f"User {normalized!r} not found.")
    return user


async def _create_token(email: str, name: str) -> CreatedApiToken:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, tokens = _build_services(session)
            user = await _find_user(users, email)
            return await tokens.create(user_id=user.id, name=name)
    finally:
        await engine.dispose()


async def _list_tokens(email: str) -> list[ApiTokenSummary]:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, tokens = _build_services(session)
            user = await _find_user(users, email)
            return await tokens.list(user_id=user.id)
    finally:
        await engine.dispose()


async def _revoke_token(email: str, token_id: UUID) -> ApiTokenSummary:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            users, tokens = _build_services(session)
            user = await _find_user(users, email)
            return await tokens.revoke(user_id=user.id, token_id=token_id)
    finally:
        await engine.dispose()


def _format_dt(value: datetime | None, empty_label: str) -> str:
    return value.isoformat() if value is not None else empty_label


def _print_created(created: CreatedApiToken) -> None:
    print(f"API token created: {created.token.name} ({created.token.id})")
    print(f"Prefix: {created.token.prefix}")
    print(f"Token: {created.plain_token}")
    print("Warning: copy this token now; it will not be shown again.")


def _print_list(items: list[ApiTokenSummary]) -> None:
    if not items:
        print("No API tokens found.")
        return
    for item in items:
        last_used = _format_dt(item.last_used_at, "never")
        revoked = _format_dt(item.revoked_at, "active")
        print(
            f"{item.id} | {item.name} | {item.prefix} | "
            f"created={item.created_at.isoformat()} | last_used={last_used} | revoked={revoked}"
        )


def _run_command(args: argparse.Namespace) -> None:
    if args.command == "create":
        _print_created(asyncio.run(_create_token(email=args.email, name=args.name)))
        return
    if args.command == "list":
        _print_list(asyncio.run(_list_tokens(email=args.email)))
        return
    token_id = UUID(args.token_id)
    revoked = asyncio.run(_revoke_token(email=args.email, token_id=token_id))
    print(f"API token revoked: {revoked.name} ({revoked.id}) at {revoked.revoked_at}")


def main() -> int:
    args = _parse_args()
    try:
        _run_command(args)
    except (BusinessRuleError, ValueError, ValidationError, SQLAlchemyError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Aborted.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
