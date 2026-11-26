from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api_tokens.domain import ApiToken, ApiTokenSummary
from app.api_tokens.models import ApiTokenModel


def _to_domain(model: ApiTokenModel) -> ApiToken:
    return ApiToken(
        id=model.id,
        user_id=model.user_id,
        name=model.name,
        token_hash=model.token_hash,
        prefix=model.prefix,
        created_at=model.created_at,
        last_used_at=model.last_used_at,
        revoked_at=model.revoked_at,
    )


def _to_summary(model: ApiTokenModel) -> ApiTokenSummary:
    return ApiTokenSummary(
        id=model.id,
        user_id=model.user_id,
        name=model.name,
        prefix=model.prefix,
        created_at=model.created_at,
        last_used_at=model.last_used_at,
        revoked_at=model.revoked_at,
    )


class SqlAlchemyApiTokenRepository:
    """SQLAlchemy implementation of ApiTokenRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, token: ApiToken) -> ApiToken:
        model = ApiTokenModel(
            id=token.id,
            user_id=token.user_id,
            name=token.name,
            token_hash=token.token_hash,
            prefix=token.prefix,
            created_at=token.created_at,
            last_used_at=token.last_used_at,
            revoked_at=token.revoked_at,
        )
        self._session.add(model)
        await self._session.commit()
        return _to_domain(model)

    async def get_by_id(self, token_id: UUID) -> ApiToken | None:
        model = await self._session.get(ApiTokenModel, token_id)
        return _to_domain(model) if model is not None else None

    async def get_by_hash(self, token_hash: str) -> ApiToken | None:
        stmt = select(ApiTokenModel).where(ApiTokenModel.token_hash == token_hash)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return _to_domain(model) if model is not None else None

    async def list_by_user(self, user_id: UUID) -> list[ApiTokenSummary]:
        stmt = (
            select(
                ApiTokenModel.id,
                ApiTokenModel.user_id,
                ApiTokenModel.name,
                ApiTokenModel.prefix,
                ApiTokenModel.created_at,
                ApiTokenModel.last_used_at,
                ApiTokenModel.revoked_at,
            )
            .where(ApiTokenModel.user_id == user_id)
            .order_by(ApiTokenModel.created_at, ApiTokenModel.id)
        )
        result = await self._session.execute(stmt)
        return [
            ApiTokenSummary(
                id=row.id,
                user_id=row.user_id,
                name=row.name,
                prefix=row.prefix,
                created_at=row.created_at,
                last_used_at=row.last_used_at,
                revoked_at=row.revoked_at,
            )
            for row in result.all()
        ]

    async def touch_last_used(self, token_id: UUID, used_at: datetime) -> bool:
        stmt = (
            update(ApiTokenModel)
            .where(
                ApiTokenModel.id == token_id,
                ApiTokenModel.revoked_at.is_(None),
            )
            .values(last_used_at=used_at)
            .returning(ApiTokenModel.id)
        )
        result = await self._session.execute(stmt)
        if result.scalar_one_or_none() is None:
            await self._session.rollback()
            return False
        await self._session.commit()
        return True

    async def revoke(self, token_id: UUID, revoked_at: datetime) -> ApiTokenSummary | None:
        stmt = (
            update(ApiTokenModel)
            .where(
                ApiTokenModel.id == token_id,
                ApiTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
            .returning(ApiTokenModel)
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is not None:
            await self._session.commit()
            return _to_summary(model)

        existing = await self._session.get(ApiTokenModel, token_id)
        return _to_summary(existing) if existing is not None else None
