from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

import app.api_tokens.domain as domain_module
from app.api_tokens.domain import ApiTokenSummary


def test_api_token_summary_is_frozen() -> None:
    now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    summary = ApiTokenSummary(
        id=uuid4(),
        user_id=uuid4(),
        name="Claude Code",
        prefix="lfk_12345678",
        created_at=now,
        last_used_at=None,
        revoked_at=None,
    )

    with pytest.raises(FrozenInstanceError):
        summary.name = "Changed"  # type: ignore[misc]


def test_api_tokens_domain_does_not_import_framework_libraries() -> None:
    assert domain_module.__file__ is not None
    source_text = Path(domain_module.__file__).read_text(encoding="utf-8")
    for forbidden in ("fastapi", "pydantic", "sqlalchemy"):
        assert forbidden not in source_text
