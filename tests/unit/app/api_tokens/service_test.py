import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.api_tokens.domain import (
    API_TOKEN_DISPLAY_PREFIX_LENGTH,
    API_TOKEN_PREFIX,
    ApiToken,
    ApiTokenSummary,
)
from app.api_tokens.errors import ApiTokenNotFound, ApiTokenUserNotFound, InvalidApiTokenName
from app.api_tokens.service import ApiTokenService
from app.auth.tokens import hash_refresh_token
from app.errors import BusinessRuleError
from app.users.domain import User


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeUserLookup:
    def __init__(self) -> None:
        self.by_id: dict[UUID, User] = {}

    def add_user(self, *, user_id: UUID | None = None, is_active: bool = True) -> User:
        now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
        user = User(
            id=user_id or uuid4(),
            email="owner@example.com",
            password_hash="hashed",
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        self.by_id[user.id] = user
        return user

    async def get_by_id(self, user_id: UUID) -> User | None:
        return self.by_id.get(user_id)


def _to_summary(token: ApiToken) -> ApiTokenSummary:
    return ApiTokenSummary(
        id=token.id,
        user_id=token.user_id,
        name=token.name,
        prefix=token.prefix,
        created_at=token.created_at,
        last_used_at=token.last_used_at,
        revoked_at=token.revoked_at,
    )


class FakeApiTokenRepository:
    def __init__(self) -> None:
        self.tokens: dict[UUID, ApiToken] = {}

    async def add(self, token: ApiToken) -> ApiToken:
        self.tokens[token.id] = token
        return token

    async def get_by_id(self, token_id: UUID) -> ApiToken | None:
        return self.tokens.get(token_id)

    async def get_by_hash(self, token_hash: str) -> ApiToken | None:
        return next((t for t in self.tokens.values() if t.token_hash == token_hash), None)

    async def list_by_user(self, user_id: UUID) -> list[ApiTokenSummary]:
        matching = [t for t in self.tokens.values() if t.user_id == user_id]
        matching.sort(key=lambda t: (t.created_at, t.id))
        return [_to_summary(t) for t in matching]

    async def touch_last_used(self, token_id: UUID, used_at: datetime) -> bool:
        token = self.tokens.get(token_id)
        if token is None or token.revoked_at is not None:
            return False
        self.tokens[token_id] = replace(token, last_used_at=used_at)
        return True

    async def revoke(self, token_id: UUID, revoked_at: datetime) -> ApiTokenSummary | None:
        token = self.tokens.get(token_id)
        if token is None:
            return None
        if token.revoked_at is None:
            token = replace(token, revoked_at=revoked_at)
            self.tokens[token_id] = token
        return _to_summary(token)


def _make_service(
    now: datetime | None = None,
) -> tuple[ApiTokenService, FakeApiTokenRepository, FakeUserLookup, FakeClock]:
    clock = FakeClock(now or datetime(2026, 11, 26, 10, 0, tzinfo=UTC))
    repo = FakeApiTokenRepository()
    users = FakeUserLookup()
    service = ApiTokenService(tokens=repo, users=users, clock=clock)
    return service, repo, users, clock


async def test_create_returns_lfk_token_once_and_stores_only_sha256_hash() -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    service, repo, users, _ = _make_service(now=now)
    user = users.add_user()

    created = await service.create(user_id=user.id, name="  Claude Code  ")

    assert created.plain_token.startswith(API_TOKEN_PREFIX)
    assert len(created.plain_token) > len(API_TOKEN_PREFIX) + 32
    assert created.token.name == "Claude Code"
    assert created.token.prefix == created.plain_token[:API_TOKEN_DISPLAY_PREFIX_LENGTH]
    assert created.token.created_at == now
    assert created.token.last_used_at is None
    assert created.token.revoked_at is None

    stored = repo.tokens[created.token.id]
    assert stored.token_hash == hash_refresh_token(created.plain_token)
    assert stored.token_hash != created.plain_token
    assert not hasattr(created.token, "token_hash")


async def test_create_rejects_blank_or_too_long_name_and_missing_user() -> None:
    service, _, users, _ = _make_service()
    user = users.add_user()

    with pytest.raises(InvalidApiTokenName) as blank_exc:
        await service.create(user_id=user.id, name="   ")
    assert isinstance(blank_exc.value, BusinessRuleError)

    with pytest.raises(InvalidApiTokenName):
        await service.create(user_id=user.id, name="x" * 101)

    with pytest.raises(ApiTokenUserNotFound) as user_exc:
        await service.create(user_id=uuid4(), name="CLI")
    assert isinstance(user_exc.value, BusinessRuleError)


async def test_verify_accepts_valid_token_and_updates_last_used_at() -> None:
    created_at = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    service, repo, users, clock = _make_service(now=created_at)
    user = users.add_user()
    created = await service.create(user_id=user.id, name="MCP client")

    used_at = created_at + timedelta(hours=2)
    clock.current = used_at
    verified_user_id = await service.verify(created.plain_token)

    assert verified_user_id == user.id
    assert repo.tokens[created.token.id].last_used_at == used_at


async def test_verify_rejects_revoked_unknown_malformed_and_deleted_user_uniformly(
    caplog: pytest.LogCaptureFixture,
) -> None:
    created_at = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    service, repo, users, clock = _make_service(now=created_at)
    owner = users.add_user()
    revoked = await service.create(user_id=owner.id, name="Revoked")
    orphan = await service.create(user_id=owner.id, name="Orphan")

    clock.current = created_at + timedelta(minutes=5)
    await service.revoke(user_id=owner.id, token_id=revoked.token.id)

    unknown_token = f"{API_TOKEN_PREFIX}unknown_secret_value_not_in_repo"
    malformed_tokens = ["", "   ", "not-an-lfk-token", API_TOKEN_PREFIX, f" {revoked.plain_token}"]

    with caplog.at_level(logging.DEBUG):
        assert await service.verify(revoked.plain_token) is None
        assert await service.verify(unknown_token) is None
        for malformed in malformed_tokens:
            assert await service.verify(malformed) is None

        users.by_id.pop(owner.id)
        assert await service.verify(orphan.plain_token) is None

        inactive = users.add_user(is_active=False)
        inactive_token = ApiToken(
            id=uuid4(),
            user_id=inactive.id,
            name="Inactive",
            token_hash=hash_refresh_token(f"{API_TOKEN_PREFIX}inactive_user_token_value"),
            prefix="lfk_inactive",
            created_at=created_at,
            last_used_at=None,
            revoked_at=None,
        )
        await repo.add(inactive_token)
        assert await service.verify(f"{API_TOKEN_PREFIX}inactive_user_token_value") is None

    assert repo.tokens[revoked.token.id].last_used_at is None
    assert repo.tokens[orphan.token.id].last_used_at is None
    assert revoked.plain_token not in caplog.text
    assert orphan.plain_token not in caplog.text
    assert unknown_token not in caplog.text


async def test_list_returns_user_tokens_without_exposing_hash() -> None:
    created_at = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    service, _, users, clock = _make_service(now=created_at)
    alice = users.add_user()
    bob = users.add_user()

    first = await service.create(user_id=alice.id, name="Laptop")
    clock.current = created_at + timedelta(minutes=1)
    second = await service.create(user_id=alice.id, name="Desktop")
    await service.create(user_id=bob.id, name="Bob token")

    clock.current = created_at + timedelta(minutes=2)
    await service.verify(first.plain_token)
    clock.current = created_at + timedelta(minutes=3)
    await service.revoke(user_id=alice.id, token_id=second.token.id)

    listed = await service.list(user_id=alice.id)

    assert [item.name for item in listed] == ["Laptop", "Desktop"]
    assert listed[0].prefix == first.token.prefix
    assert listed[0].created_at == created_at
    assert listed[0].last_used_at == created_at + timedelta(minutes=2)
    assert listed[0].revoked_at is None
    assert listed[1].revoked_at == created_at + timedelta(minutes=3)
    for item in listed:
        assert not hasattr(item, "token_hash")


async def test_revoke_only_affects_owners_token() -> None:
    created_at = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    service, repo, users, clock = _make_service(now=created_at)
    alice = users.add_user()
    bob = users.add_user()
    alice_token = await service.create(user_id=alice.id, name="Alice token")

    with pytest.raises(ApiTokenNotFound) as exc_info:
        await service.revoke(user_id=bob.id, token_id=alice_token.token.id)
    assert isinstance(exc_info.value, BusinessRuleError)
    assert repo.tokens[alice_token.token.id].revoked_at is None

    with pytest.raises(ApiTokenNotFound):
        await service.revoke(user_id=alice.id, token_id=uuid4())

    revoke_time = created_at + timedelta(minutes=10)
    clock.current = revoke_time
    revoked_summary = await service.revoke(user_id=alice.id, token_id=alice_token.token.id)
    assert revoked_summary.revoked_at == revoke_time

    clock.current = revoke_time + timedelta(minutes=5)
    idempotent_summary = await service.revoke(user_id=alice.id, token_id=alice_token.token.id)
    assert idempotent_summary.revoked_at == revoke_time
