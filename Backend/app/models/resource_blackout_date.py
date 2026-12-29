import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ResourceBlackoutDate(Base):
    __tablename__ = "resource_blackout_dates"
    __table_args__ = (
        CheckConstraint(
            "blackout_end > blackout_start",
            name="ck_resource_blackout_dates_range",
        ),
        Index(
            "ix_resource_blackout_dates_range",
            "resource_id",
            text("tstzrange(blackout_start, blackout_end, '[)')"),
            postgresql_using="gist",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("provider_resources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )

    blackout_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    blackout_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
