from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from uuid import UUID, uuid4

from mcp.server.auth.provider import AccessToken

from app.mcp.auth import ApiTokenVerifier, TokenVerificationPort


class FakeApiTokenVerifierService:
    def __init__(self, mapping: dict[str, UUID]) -> None:
        self.mapping = mapping

    async def verify(self, plain: str) -> UUID | None:
        return self.mapping.get(plain)


def _make_scope(
    mapping: dict[str, UUID],
) -> Callable[[], AbstractAsyncContextManager[TokenVerificationPort]]:
    @asynccontextmanager
    async def _scope() -> AsyncIterator[TokenVerificationPort]:
        yield FakeApiTokenVerifierService(mapping)

    return _scope


async def test_api_token_verifier_returns_access_token_for_valid_token() -> None:
    user_id = uuid4()
    token = "lfk_valid_token"
    verifier = ApiTokenVerifier(verifier_scope=_make_scope({token: user_id}))

    result = await verifier.verify_token(token)

    assert isinstance(result, AccessToken)
    assert result.subject == str(user_id)
    assert result.client_id == str(user_id)
    assert result.token == token


async def test_api_token_verifier_returns_none_for_unknown_or_jwt_token() -> None:
    verifier = ApiTokenVerifier(verifier_scope=_make_scope({}))

    assert await verifier.verify_token("lfk_missing") is None
    assert await verifier.verify_token("eyJhbGciOiJIUzI1NiJ9.payload.sig") is None
