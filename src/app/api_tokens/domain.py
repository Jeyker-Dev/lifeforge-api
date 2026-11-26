from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

API_TOKEN_PREFIX = "lfk_"
API_TOKEN_DISPLAY_PREFIX_LENGTH = 12
MAX_API_TOKEN_NAME_LENGTH = 100


@dataclass(frozen=True, slots=True)
class ApiToken:
    """Domain entity representing a persisted personal API token."""

    id: UUID
    user_id: UUID
    name: str
    token_hash: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


@dataclass(frozen=True, slots=True)
class ApiTokenSummary:
    """Public metadata of a personal API token; never includes the hash."""

    id: UUID
    user_id: UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


@dataclass(frozen=True, slots=True)
class CreatedApiToken:
    """One-time result of creating a personal API token."""

    token: ApiTokenSummary
    plain_token: str


class ActiveUser(Protocol):
    """Minimal user view required to validate token ownership."""

    @property
    def is_active(self) -> bool: ...


class UserLookup(Protocol):
    """Port to verify that a token's owning user exists and is active."""

    async def get_by_id(self, user_id: UUID) -> ActiveUser | None: ...


class ApiTokenRepository(Protocol):
    """Persistence port for personal API tokens."""

    async def add(self, token: ApiToken) -> ApiToken: ...

    async def get_by_id(self, token_id: UUID) -> ApiToken | None: ...

    async def get_by_hash(self, token_hash: str) -> ApiToken | None: ...

    async def list_by_user(self, user_id: UUID) -> list[ApiTokenSummary]: ...

    async def touch_last_used(self, token_id: UUID, used_at: datetime) -> bool: ...

    async def revoke(self, token_id: UUID, revoked_at: datetime) -> ApiTokenSummary | None: ...
