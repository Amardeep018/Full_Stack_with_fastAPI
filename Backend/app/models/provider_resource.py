import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ProviderResource(Base):
    __tablename__ = "provider_resources"
    __table_args__ = (
        UniqueConstraint(
            "id",
            "provider_id",
            name="uq_provider_resources_id_provider",
        ),
        CheckConstraint(
            "slot_interval_minutes IS NULL OR slot_interval_minutes > 0",
            name="ck_provider_resources_slot_interval_positive",
        ),
        Index(
            "uq_provider_resources_one_default",
            "provider_id",
            unique=True,
            postgresql_where=text("is_default = true"),
        ),
        Index(
            "uq_provider_resources_active_name_per_provider",
            "provider_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vendor_profiles.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(
        String(40),
        default="default",
        server_default="default",
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Nullable so no default slot generation interval is invented
    slot_interval_minutes: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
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
