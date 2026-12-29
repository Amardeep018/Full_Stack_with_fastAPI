import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["service_id", "provider_id"],
            ["services.id", "services.provider_id"],
            name="fk_bookings_service_provider",
            ondelete="SET NULL (service_id)",
        ),
        ForeignKeyConstraint(
            ["resource_id", "provider_id"],
            ["provider_resources.id", "provider_resources.provider_id"],
            name="fk_bookings_resource_provider",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'in_progress', 'completed', 'cancelled')",
            name="ck_bookings_status",
        ),
        CheckConstraint("amount >= 0", name="ck_bookings_amount_non_negative"),
        CheckConstraint(
            "(slot_start IS NULL AND slot_end IS NULL) "
            "OR (slot_start IS NOT NULL AND slot_end IS NOT NULL AND slot_end > slot_start)",
            name="ck_bookings_slot_pair",
        ),
        ExcludeConstraint(
            ("resource_id", "="),
            (text("tstzrange(slot_start, slot_end, '[)')"), "&&"),
            name="ex_bookings_no_resource_overlap",
            using="gist",
            where=text(
                "status IN ('pending', 'confirmed', 'in_progress', 'completed') "
                "AND resource_id IS NOT NULL "
                "AND slot_start IS NOT NULL "
                "AND slot_end IS NOT NULL"
            ),
        ),
        Index(
            "ix_bookings_resource_slot",
            "resource_id",
            "slot_start",
            "slot_end",
            postgresql_where=text(
                "status IN ('pending', 'confirmed', 'in_progress', 'completed') "
                "AND resource_id IS NOT NULL "
                "AND slot_start IS NOT NULL"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("events.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        index=True,
        nullable=True,
    )
    # Nullable for legacy date-only bookings; composite FK enforces same provider
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        index=True,
        nullable=True,
    )

    booking_date: Mapped[date] = mapped_column(Date, nullable=False)
    slot_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    slot_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        server_default="0.00",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        index=True,
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
