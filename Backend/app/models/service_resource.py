import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ServiceResource(Base):
    __tablename__ = "service_resources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["service_id", "provider_id"],
            ["services.id", "services.provider_id"],
            name="fk_service_resources_service",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["resource_id", "provider_id"],
            ["provider_resources.id", "provider_resources.provider_id"],
            name="fk_service_resources_resource",
            ondelete="CASCADE",
        ),
        Index("ix_service_resources_provider_id", "provider_id"),
        Index("ix_service_resources_resource_id", "resource_id"),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    resource_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
