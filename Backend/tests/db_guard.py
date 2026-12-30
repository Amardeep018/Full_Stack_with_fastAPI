"""
Strict fail-closed safety guards for isolated PostgreSQL and Redis test runs.

Tests and test migrations MUST explicitly provide TEST_DATABASE_URL and
TEST_REDIS_URL targeting the dedicated Docker test stack (wsegvp-test):
- PostgreSQL: 127.0.0.1:55432 / database=wsegvp_test / user=wsegvp_test_app
- Redis:      127.0.0.1:56379

Zero fallback to DATABASE_URL, settings.database_url, or live wsegvp_db.
"""

from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.engine import Engine

EXPECTED_TEST_DB_NAME = "wsegvp_test"
EXPECTED_TEST_DB_USER = "wsegvp_test_app"
EXPECTED_TEST_DB_PORT = 55432
EXPECTED_TEST_REDIS_PORT = 56379
_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})


class UnsafeTestEnvironmentError(RuntimeError):
    """Raised immediately whenever a test DB/Redis URL fails isolation checks."""


def validate_test_database_url(raw_url: str | None) -> str:
    if not raw_url or not raw_url.strip():
        raise UnsafeTestEnvironmentError(
            "TEST_DATABASE_URL is required for PostgreSQL tests/migrations. "
            "Refusing to fall back to DATABASE_URL or live wsegvp_db."
        )

    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)

    if not parsed.scheme.startswith("postgresql"):
        raise UnsafeTestEnvironmentError(
            f"TEST_DATABASE_URL must use a PostgreSQL scheme (got {parsed.scheme!r})."
        )

    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_LOCAL_HOSTS:
        raise UnsafeTestEnvironmentError(
            f"TEST_DATABASE_URL host must be loopback (127.0.0.1/localhost), got {host!r}."
        )

    if parsed.port != EXPECTED_TEST_DB_PORT:
        raise UnsafeTestEnvironmentError(
            f"TEST_DATABASE_URL must target isolated test port {EXPECTED_TEST_DB_PORT}, "
            f"got {parsed.port!r}. Refusing to connect to live port 5432."
        )

    db_name = parsed.path.lstrip("/")
    if db_name != EXPECTED_TEST_DB_NAME:
        raise UnsafeTestEnvironmentError(
            f"TEST_DATABASE_URL database must be exactly {EXPECTED_TEST_DB_NAME!r}, "
            f"got {db_name!r}. Refusing to connect to live wsegvp_db or another database."
        )

    user = parsed.username or ""
    if user != EXPECTED_TEST_DB_USER:
        raise UnsafeTestEnvironmentError(
            f"TEST_DATABASE_URL user must be {EXPECTED_TEST_DB_USER!r}, got {user!r}."
        )

    return cleaned


def verify_connected_test_database(connection_or_engine: Engine | object) -> dict:
    """
    Query the connected server directly to prove the live connection points to
    wsegvp_test owned by wsegvp_test_app before any test or migration executes.
    """
    def _check(conn) -> dict:
        row = conn.execute(
            text("SELECT current_database(), current_user, version()")
        ).one()
        current_db, current_user, pg_version = row[0], row[1], row[2]
        if current_db != EXPECTED_TEST_DB_NAME:
            raise UnsafeTestEnvironmentError(
                f"Connected database is {current_db!r}, expected {EXPECTED_TEST_DB_NAME!r}. Aborting."
            )
        if current_user != EXPECTED_TEST_DB_USER:
            raise UnsafeTestEnvironmentError(
                f"Connected user is {current_user!r}, expected {EXPECTED_TEST_DB_USER!r}. Aborting."
            )
        return {
            "database": current_db,
            "user": current_user,
            "version": pg_version.split(" on ")[0] if pg_version else "unknown",
        }

    if isinstance(connection_or_engine, Engine):
        with connection_or_engine.connect() as conn:
            return _check(conn)
    return _check(connection_or_engine)


def validate_test_redis_url(raw_url: str | None) -> str:
    if not raw_url or not raw_url.strip():
        raise UnsafeTestEnvironmentError(
            "TEST_REDIS_URL is required for live Redis integration tests."
        )

    cleaned = raw_url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme not in {"redis", "rediss"}:
        raise UnsafeTestEnvironmentError(
            f"TEST_REDIS_URL must use redis:// or rediss:// (got {parsed.scheme!r})."
        )

    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_LOCAL_HOSTS:
        raise UnsafeTestEnvironmentError(
            f"TEST_REDIS_URL host must be loopback (127.0.0.1/localhost), got {host!r}."
        )

    if parsed.port != EXPECTED_TEST_REDIS_PORT:
        raise UnsafeTestEnvironmentError(
            f"TEST_REDIS_URL must target isolated test port {EXPECTED_TEST_REDIS_PORT}, "
            f"got {parsed.port!r}."
        )

    return cleaned
