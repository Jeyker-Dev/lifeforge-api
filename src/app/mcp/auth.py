from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError


class TokenVerificationPort(Protocol):
    """Port for verifying personal API tokens."""

    async def verify(self, plain: str) -> UUID | None: ...


class ApiTokenVerifier:
    """MCP TokenVerifier backed by ApiTokenService (accepts only `lfk_` tokens)."""

    def __init__(
        self,
        verifier_scope: Callable[[], AbstractAsyncContextManager[TokenVerificationPort]],
    ) -> None:
        self._verifier_scope = verifier_scope

    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify a bearer token and return an AccessToken bound to its user ID."""
        async with self._verifier_scope() as service:
            user_id = await service.verify(token)
        if user_id is None:
            return None
        subject = str(user_id)
        return AccessToken(
            token=token,
            client_id=subject,
            scopes=[],
            subject=subject,
        )


def get_authenticated_user_id() -> UUID:
    """Resolve the current user's UUID from the verified MCP bearer token."""
    access_token = get_access_token()
    if access_token is None or not access_token.subject:
        raise ToolError("Authentication required")
    try:
        return UUID(access_token.subject)
    except ValueError as exc:
        raise ToolError("Authentication required") from exc
