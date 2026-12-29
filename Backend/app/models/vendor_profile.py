import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class VendorProfile(Base):
    __tablename__ = "vendor_profiles"
    __table_args__ = (
        CheckConstraint(
            "service_category IN ('Venue', 'Catering', 'Photography', 'Decoration', 'Entertainment', 'Other')",
            name="ck_vendor_profiles_category",
        ),
        CheckConstraint(
            "rating_avg >= 0 AND rating_avg <= 5",
            name="ck_vendor_profiles_rating_avg",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        unique=True,
        index=True,
        nullable=True,
    )

    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("provider_applications.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )

    business_name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    contact_person: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False)
    service_category: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    business_location: Mapped[str] = mapped_column(String(200), nullable=False)
    business_description: Mapped[str] = mapped_column(Text, nullable=False)
    # Canonical IANA timezone (e.g. 'Asia/Kolkata'); nullable until configured
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)

    rating_avg: Mapped[Decimal] = mapped_column(
        Numeric(3, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    rating_count: Mapped[int] = mapped_column(
        default=0,
        server_default="0",
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
