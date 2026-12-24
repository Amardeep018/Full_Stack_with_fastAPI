import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('registration_email_verification', 'provider_email_verification')",
            name="ck_otp_challenges_purpose",
        ),
        CheckConstraint(
            "attempts >= 0",
            name="ck_otp_challenges_attempts_non_negative",
        ),
        CheckConstraint(
            "max_attempts > 0",
            name="ck_otp_challenges_max_attempts_positive",
        ),
        Index(
            "ix_otp_challenges_lookup",
            "destination",
            "purpose",
            "consumed_at",
            "expires_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    # Nullable to support pending non-user verification flows (e.g. provider applications)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )

    # Normalized lowercase email address
    destination: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False,
    )

    # Bound verification purpose (prevents cross-flow reuse)
    purpose: Mapped[str] = mapped_column(
        String(50),
        index=True,
        nullable=False,
    )

    # HMAC-SHA256 hex digest of (purpose:destination:otp) — NEVER plaintext
    code_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    max_attempts: Mapped[int] = mapped_column(
        Integer,
        default=5,
        server_default="5",
        nullable=False,
    )

    resend_available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    # NULL means not yet consumed or invalidated
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
