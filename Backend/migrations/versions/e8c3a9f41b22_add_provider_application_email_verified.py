"""add email_verified columns to provider_applications

Revision ID: e8c3a9f41b22
Revises: d4e8b2a19c03
Create Date: 2026-12-23 20:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e8c3a9f41b22"
down_revision: Union[str, Sequence[str], None] = "d4e8b2a19c03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "provider_applications",
        sa.Column(
            "email_verified",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )
    op.add_column(
        "provider_applications",
        sa.Column(
            "email_verified_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("provider_applications", "email_verified_at")
    op.drop_column("provider_applications", "email_verified")
