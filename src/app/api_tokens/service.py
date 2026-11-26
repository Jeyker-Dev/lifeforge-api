import builtins
from uuid import UUID, uuid4

from app.api_tokens.domain import (
    API_TOKEN_DISPLAY_PREFIX_LENGTH,
    API_TOKEN_PREFIX,
    MAX_API_TOKEN_NAME_LENGTH,
    ApiToken,
    ApiTokenRepository,
    ApiTokenSummary,
    CreatedApiToken,
    UserLookup,
)
from app.api_tokens.errors import ApiTokenNotFound, ApiTokenUserNotFound, InvalidApiTokenName
from app.auth.tokens import generate_opaque_token, hash_opaque_token
from app.clock import Clock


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


def _is_well_formed(plain: str) -> bool:
    if not plain or not plain.startswith(API_TOKEN_PREFIX):
        return False
    if len(plain) <= len(API_TOKEN_PREFIX):
        return False
    return not any(ch.isspace() for ch in plain)


class ApiTokenService:
    """Application service for personal API token lifecycle and verification."""

    def __init__(
        self,
        tokens: ApiTokenRepository,
        users: UserLookup,
        clock: Clock,
    ) -> None:
        self._tokens = tokens
        self._users = users
        self._clock = clock

    async def create(self, user_id: UUID, name: str) -> CreatedApiToken:
        """Create a new personal API token for an active user and return it once."""
        cleaned_name = name.strip()
        if not cleaned_name or len(cleaned_name) > MAX_API_TOKEN_NAME_LENGTH:
            raise InvalidApiTokenName(
                f"Token name must be between 1 and {MAX_API_TOKEN_NAME_LENGTH} characters."
            )

        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise ApiTokenUserNotFound(f"Active user {user_id} not found.")

        plain_token = f"{API_TOKEN_PREFIX}{generate_opaque_token()}"
        record = ApiToken(
            id=uuid4(),
            user_id=user_id,
            name=cleaned_name,
            token_hash=hash_opaque_token(plain_token),
            prefix=plain_token[:API_TOKEN_DISPLAY_PREFIX_LENGTH],
            created_at=self._clock.now(),
            last_used_at=None,
            revoked_at=None,
        )
        saved = await self._tokens.add(record)
        return CreatedApiToken(token=_to_summary(saved), plain_token=plain_token)

    async def list(self, user_id: UUID) -> builtins.list[ApiTokenSummary]:
        """List personal API token metadata for a user without exposing hashes."""
        return await self._tokens.list_by_user(user_id)

    async def revoke(self, user_id: UUID, token_id: UUID) -> ApiTokenSummary:
        """Revoke a personal API token owned by the given user."""
        existing = await self._tokens.get_by_id(token_id)
        if existing is None or existing.user_id != user_id:
            raise ApiTokenNotFound(f"API token {token_id} not found.")

        revoked = await self._tokens.revoke(token_id, revoked_at=self._clock.now())
        if revoked is None:
            raise ApiTokenNotFound(f"API token {token_id} not found.")
        return revoked

    async def verify(self, plain: str) -> UUID | None:
        """Verify a plain API token, update last_used_at, and return its owner's user ID."""
        if not _is_well_formed(plain):
            return None

        record = await self._tokens.get_by_hash(hash_opaque_token(plain))
        if record is None or record.revoked_at is not None:
            return None

        user = await self._users.get_by_id(record.user_id)
        if user is None or not user.is_active:
            return None

        updated = await self._tokens.touch_last_used(record.id, used_at=self._clock.now())
        return record.user_id if updated else None
