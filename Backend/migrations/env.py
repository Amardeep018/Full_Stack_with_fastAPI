
from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.database.base import Base

# Import all models so Alembic can detect their tables
import app.models


# Alembic configuration
config = context.config

# Load logging configuration
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Explicit isolated test migration mode: NEVER falls back to settings.database_url
_x_args = context.get_x_argument(as_dictionary=True)
_is_test_target = (
    _x_args.get("target") == "test"
    or os.getenv("ALEMBIC_TARGET", "").strip().lower() == "test"
)

if _is_test_target:
    from tests.db_guard import (
        validate_test_database_url,
        verify_connected_test_database,
    )

    _resolved_url = validate_test_database_url(os.getenv("TEST_DATABASE_URL"))
else:
    _resolved_url = settings.database_url

# Escape percentage signs for ConfigParser
config.set_main_option(
    "sqlalchemy.url",
    _resolved_url.replace("%", "%%"),
)


# SQLAlchemy metadata for migration autogeneration
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """
    Run migrations without creating a database connection.
    """

    url = config.get_main_option("sqlalchemy.url")

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations using a live database connection.
    """

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    if _is_test_target:
        verify_connected_test_database(connectable)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
