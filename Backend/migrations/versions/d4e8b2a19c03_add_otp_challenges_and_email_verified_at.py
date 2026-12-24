"""add otp_challenges table and users email_verified_at column

Revision ID: d4e8b2a19c03
Revises: c7a1f3d92b10
Create Date: 2026-12-23 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e8b2a19c03"
down_revision: Union[str, Sequence[str], None] = "c7a1f3d92b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Preserve existing pre-OTP accounts so they are not locked out on rollout
    op.execute(
        """
        UPDATE users
        SET is_verified = TRUE, email_verified_at = created_at
        WHERE is_verified = FALSE
        """
    )

    op.create_table(
        "otp_challenges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("destination", sa.String(length=255), nullable=False),
        sa.Column("purpose", sa.String(length=50), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("resend_available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose IN ('registration_email_verification', 'provider_email_verification')",
            name="ck_otp_challenges_purpose",
        ),
        sa.CheckConstraint(
            "attempts >= 0",
            name="ck_otp_challenges_attempts_non_negative",
        ),
        sa.CheckConstraint(
            "max_attempts > 0",
            name="ck_otp_challenges_max_attempts_positive",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_otp_challenges_destination"),
        "otp_challenges",
        ["destination"],
        unique=False,
    )
    op.create_index(
        op.f("ix_otp_challenges_purpose"),
        "otp_challenges",
        ["purpose"],
        unique=False,
    )
    op.create_index(
        op.f("ix_otp_challenges_user_id"),
        "otp_challenges",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_otp_challenges_lookup",
        "otp_challenges",
        ["destination", "purpose", "consumed_at", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_otp_challenges_lookup", table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_user_id"), table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_purpose"), table_name="otp_challenges")
    op.drop_index(op.f("ix_otp_challenges_destination"), table_name="otp_challenges")
    op.drop_table("otp_challenges")
    op.drop_column("users", "email_verified_at")
