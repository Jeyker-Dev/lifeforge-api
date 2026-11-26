from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_MCP_ALLOWED_HOSTS: tuple[str, ...] = (
    "localhost",
    "localhost:*",
    "127.0.0.1",
    "127.0.0.1:*",
    "[::1]",
    "[::1]:*",
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(min_length=1)
    jwt_secret: SecretStr = Field(min_length=32)
    access_token_ttl_minutes: int = Field(default=15, gt=0)
    refresh_token_ttl_days: int = Field(default=30, gt=0)
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_MCP_ALLOWED_HOSTS),
        min_length=1,
    )

    @field_validator("mcp_allowed_hosts", mode="before")
    @classmethod
    def _parse_mcp_allowed_hosts(cls, value: object) -> list[str]:
        if isinstance(value, str):
            hosts = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list | tuple):
            hosts = [str(item).strip() for item in value if str(item).strip()]
        else:
            raise ValueError("mcp_allowed_hosts must be a comma-separated string or list of hosts")
        if not hosts:
            raise ValueError("mcp_allowed_hosts must contain at least one host")
        return hosts


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache application settings once at startup."""
    return Settings()
