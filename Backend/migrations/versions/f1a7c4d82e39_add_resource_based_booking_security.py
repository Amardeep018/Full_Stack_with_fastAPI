"""add resource-based booking security, availability, and idempotency tables

Revision ID: f1a7c4d82e39
Revises: e8c3a9f41b22
Create Date: 2026-12-24 12:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f1a7c4d82e39"
down_revision: Union[str, Sequence[str], None] = "e8c3a9f41b22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Trusted PostgreSQL extension required for GiST exclusion constraints
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # 2. Nullable IANA timezone on vendor_profiles (no default timezone invented)
    op.add_column(
        "vendor_profiles",
        sa.Column("timezone", sa.String(length=64), nullable=True),
    )

    # 3. Nullable duration_minutes + composite unique key on services
    op.add_column(
        "services",
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_services_duration_positive",
        "services",
        "duration_minutes IS NULL OR duration_minutes > 0",
    )
    op.create_unique_constraint(
        "uq_services_id_provider",
        "services",
        ["id", "provider_id"],
    )

    # 4. Bookable provider resources
    op.create_table(
        "provider_resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "resource_type",
            sa.String(length=40),
            server_default="default",
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("slot_interval_minutes", sa.Integer(), nullable=True),
        sa.Column(
            "is_default",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "slot_interval_minutes IS NULL OR slot_interval_minutes > 0",
            name="ck_provider_resources_slot_interval_positive",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["vendor_profiles.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id",
            "provider_id",
            name="uq_provider_resources_id_provider",
        ),
    )
    op.create_index(
        op.f("ix_provider_resources_provider_id"),
        "provider_resources",
        ["provider_id"],
        unique=False,
    )
    op.create_index(
        "uq_provider_resources_one_default",
        "provider_resources",
        ["provider_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )
    op.create_index(
        "uq_provider_resources_active_name_per_provider",
        "provider_resources",
        ["provider_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )

    # 5. Service-to-resource mapping with DB-enforced same-provider composite FKs
    op.create_table(
        "service_resources",
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["service_id", "provider_id"],
            ["services.id", "services.provider_id"],
            name="fk_service_resources_service",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resource_id", "provider_id"],
            ["provider_resources.id", "provider_resources.provider_id"],
            name="fk_service_resources_resource",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("service_id", "resource_id"),
    )
    op.create_index(
        "ix_service_resources_provider_id",
        "service_resources",
        ["provider_id"],
        unique=False,
    )
    op.create_index(
        "ix_service_resources_resource_id",
        "service_resources",
        ["resource_id"],
        unique=False,
    )

    # 6. Resource-specific recurring operating hours (zero default rows invented)
    op.create_table(
        "resource_operating_hours",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("day_of_week", sa.SmallInteger(), nullable=False),
        sa.Column("open_time", sa.Time(), nullable=False),
        sa.Column("close_time", sa.Time(), nullable=False),
        sa.Column(
            "spans_midnight",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "day_of_week BETWEEN 0 AND 6",
            name="ck_resource_operating_hours_day_of_week",
        ),
        sa.CheckConstraint(
            "(spans_midnight = false AND close_time > open_time) "
            "OR (spans_midnight = true AND close_time < open_time)",
            name="ck_resource_operating_hours_window",
        ),
        sa.ForeignKeyConstraint(
            ["resource_id"],
            ["provider_resources.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_resource_operating_hours_resource_day",
        "resource_operating_hours",
        ["resource_id", "day_of_week"],
        unique=False,
        postgresql_where=sa.text("is_active = true"),
    )

    # 7. Resource-specific blackout ranges (full-day or partial-day UTC intervals)
    op.create_table(
        "resource_blackout_dates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("blackout_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blackout_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "blackout_end > blackout_start",
            name="ck_resource_blackout_dates_range",
        ),
        sa.ForeignKeyConstraint(
            ["resource_id"],
            ["provider_resources.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_resource_blackout_dates_resource_id"),
        "resource_blackout_dates",
        ["resource_id"],
        unique=False,
    )
    op.execute(
        """
        CREATE INDEX ix_resource_blackout_dates_range
        ON resource_blackout_dates
        USING gist (resource_id, tstzrange(blackout_start, blackout_end, '[)'))
        """
    )

    # 8. Backfill one default resource per existing vendor profile lacking one
    #    Leaves timezone, duration_minutes, and slot_interval_minutes NULL
    op.execute(
        """
        INSERT INTO provider_resources (
            id, provider_id, name, resource_type, description,
            slot_interval_minutes, is_default, is_active, created_at, updated_at
        )
        SELECT
            gen_random_uuid(), vp.id, vp.business_name, 'default', NULL,
            NULL, TRUE, vp.is_active, now(), now()
        FROM vendor_profiles vp
        WHERE NOT EXISTS (
            SELECT 1
            FROM provider_resources pr
            WHERE pr.provider_id = vp.id AND pr.is_default = TRUE
        )
        """
    )

    # 9. Extend bookings with nullable resource/slot columns & integrity constraints
    op.add_column("bookings", sa.Column("resource_id", sa.Uuid(), nullable=True))
    op.add_column(
        "bookings",
        sa.Column("slot_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("slot_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("ix_bookings_resource_id"),
        "bookings",
        ["resource_id"],
        unique=False,
    )

    # Replace single-column service FK with composite FK using PG15+ column-specific SET NULL
    op.drop_constraint("bookings_service_id_fkey", "bookings", type_="foreignkey")
    op.execute(
        """
        ALTER TABLE bookings
        ADD CONSTRAINT fk_bookings_service_provider
        FOREIGN KEY (service_id, provider_id)
        REFERENCES services (id, provider_id)
        ON DELETE SET NULL (service_id)
        """
    )

    # Composite FK guaranteeing non-NULL resource_id belongs to provider_id
    op.create_foreign_key(
        "fk_bookings_resource_provider",
        "bookings",
        "provider_resources",
        ["resource_id", "provider_id"],
        ["id", "provider_id"],
        ondelete="RESTRICT",
    )

    op.create_check_constraint(
        "ck_bookings_slot_pair",
        "bookings",
        "(slot_start IS NULL AND slot_end IS NULL) "
        "OR (slot_start IS NOT NULL AND slot_end IS NOT NULL AND slot_end > slot_start)",
    )

    op.drop_constraint("ck_bookings_status", "bookings", type_="check")
    op.create_check_constraint(
        "ck_bookings_status",
        "bookings",
        "status IN ('pending', 'confirmed', 'in_progress', 'completed', 'cancelled')",
    )

    # Per-resource half-open [) overlap exclusion constraint (NOT provider-wide)
    op.execute(
        """
        ALTER TABLE bookings
        ADD CONSTRAINT ex_bookings_no_resource_overlap
        EXCLUDE USING gist (
            resource_id WITH =,
            tstzrange(slot_start, slot_end, '[)') WITH &&
        )
        WHERE (
            status IN ('pending', 'confirmed', 'in_progress', 'completed')
            AND resource_id IS NOT NULL
            AND slot_start IS NOT NULL
            AND slot_end IS NOT NULL
        )
        """
    )
    op.create_index(
        "ix_bookings_resource_slot",
        "bookings",
        ["resource_id", "slot_start", "slot_end"],
        unique=False,
        postgresql_where=sa.text(
            "status IN ('pending', 'confirmed', 'in_progress', 'completed') "
            "AND resource_id IS NOT NULL "
            "AND slot_start IS NOT NULL"
        ),
    )

    # 10. Idempotency keys scoped to (user_id, endpoint, idempotency_key)
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="in_progress",
            nullable=False,
        ),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column(
            "response_body",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("resource_booking_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('in_progress', 'completed')",
            name="ck_idempotency_status",
        ),
        sa.CheckConstraint(
            "status = 'in_progress' "
            "OR (response_status IS NOT NULL AND response_body IS NOT NULL)",
            name="ck_idempotency_completed_response",
        ),
        sa.ForeignKeyConstraint(
            ["resource_booking_id"],
            ["bookings.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "endpoint",
            "idempotency_key",
            name="uq_idempotency_user_endpoint_key",
        ),
    )
    op.create_index(
        "ix_idempotency_keys_expires_at",
        "idempotency_keys",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_idempotency_keys_resource_booking_id"),
        "idempotency_keys",
        ["resource_booking_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_idempotency_keys_user_id"),
        "idempotency_keys",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema safely without dropping btree_gist or destroying in_progress data."""
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM bookings WHERE status = 'in_progress') THEN
                RAISE EXCEPTION 'Cannot downgrade: bookings with status ''in_progress'' exist. Resolve or migrate them before downgrading.';
            END IF;
        END $$
        """
    )

    op.drop_index(op.f("ix_idempotency_keys_user_id"), table_name="idempotency_keys")
    op.drop_index(
        op.f("ix_idempotency_keys_resource_booking_id"),
        table_name="idempotency_keys",
    )
    op.drop_index("ix_idempotency_keys_expires_at", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")

    op.drop_index("ix_bookings_resource_slot", table_name="bookings")
    op.execute(
        "ALTER TABLE bookings DROP CONSTRAINT ex_bookings_no_resource_overlap"
    )
    op.drop_constraint("ck_bookings_status", "bookings", type_="check")
    op.create_check_constraint(
        "ck_bookings_status",
        "bookings",
        "status IN ('pending', 'confirmed', 'completed', 'cancelled')",
    )
    op.drop_constraint("ck_bookings_slot_pair", "bookings", type_="check")
    op.drop_constraint("fk_bookings_resource_provider", "bookings", type_="foreignkey")
    op.drop_constraint("fk_bookings_service_provider", "bookings", type_="foreignkey")
    op.create_foreign_key(
        "bookings_service_id_fkey",
        "bookings",
        "services",
        ["service_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_index(op.f("ix_bookings_resource_id"), table_name="bookings")
    op.drop_column("bookings", "slot_end")
    op.drop_column("bookings", "slot_start")
    op.drop_column("bookings", "resource_id")

    op.execute("DROP INDEX IF EXISTS ix_resource_blackout_dates_range")
    op.drop_index(
        op.f("ix_resource_blackout_dates_resource_id"),
        table_name="resource_blackout_dates",
    )
    op.drop_table("resource_blackout_dates")

    op.drop_index(
        "ix_resource_operating_hours_resource_day",
        table_name="resource_operating_hours",
    )
    op.drop_table("resource_operating_hours")

    op.drop_index("ix_service_resources_resource_id", table_name="service_resources")
    op.drop_index("ix_service_resources_provider_id", table_name="service_resources")
    op.drop_table("service_resources")

    op.drop_index(
        "uq_provider_resources_active_name_per_provider",
        table_name="provider_resources",
    )
    op.drop_index("uq_provider_resources_one_default", table_name="provider_resources")
    op.drop_index(
        op.f("ix_provider_resources_provider_id"),
        table_name="provider_resources",
    )
    op.drop_table("provider_resources")

    op.drop_constraint("uq_services_id_provider", "services", type_="unique")
    op.drop_constraint("ck_services_duration_positive", "services", type_="check")
    op.drop_column("services", "duration_minutes")

    op.drop_column("vendor_profiles", "timezone")
    # Intentionally do NOT drop btree_gist extension
