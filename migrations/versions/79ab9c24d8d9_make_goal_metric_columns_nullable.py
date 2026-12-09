"""make goal metric columns nullable

Revision ID: 79ab9c24d8d9
Revises: b094dcc89286
Create Date: 2026-12-01 12:10:09.324227

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "79ab9c24d8d9"
down_revision: str | Sequence[str] | None = "b094dcc89286"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column("goals", "metric_current", existing_type=sa.Double(), nullable=True)
    op.alter_column("goals", "metric_target", existing_type=sa.Double(), nullable=True)
    op.alter_column("goals", "metric_unit", existing_type=sa.String(length=60), nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column("goals", "metric_unit", existing_type=sa.String(length=60), nullable=False)
    op.alter_column("goals", "metric_target", existing_type=sa.Double(), nullable=False)
    op.alter_column("goals", "metric_current", existing_type=sa.Double(), nullable=False)
