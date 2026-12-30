"""
Strict test-database isolation harness for PostgreSQL-dependent pytest suites.

- Unit/SQLite suites run untouched without requiring Docker or TEST_DATABASE_URL.
- PostgreSQL integration suites explicitly require TEST_DATABASE_URL targeting
  127.0.0.1:55432 / database=wsegvp_test / user=wsegvp_test_app.
- Zero fallback to DATABASE_URL, settings.database_url, or live wsegvp_db.
"""

import os
import sys

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import DEFAULT_PERMISSIONS, ROLE_PERMISSION_MAP
from app.database import session as db_session_module
from app.database.session import get_db
from app.main import app
from app.models.associations import role_permissions
from app.models.permission import Permission
from app.models.role import Role
from tests.db_guard import (
    validate_test_database_url,
    verify_connected_test_database,
)

PG_DEPENDENT_MODULES = frozenset(
    {
        "test_booking_security",
        "test_concurrency_hardening",
        "test_resource_management",
        "test_registration_otp",
        "test_provider_otp",
        "test_pg_phase5_and_redis_integration",
    }
)

_SYSTEM_ROLES = (
    ("end_user", "Regular customer using the platform."),
    ("service_provider", "Approved service provider on the platform."),
    ("moderator", "Moderator managing platform activities."),
    ("super_admin", "Administrator with full system access."),
)

_TEST_ENGINE = None
_TEST_SESSION_FACTORY = None


def _is_pg_dependent_node(item) -> bool:
    stem = os.path.splitext(os.path.basename(str(item.path)))[0]
    return stem in PG_DEPENDENT_MODULES


def _seed_system_roles_only(session_factory) -> None:
    """
    Ensure the 4 system roles and role-permission mappings exist inside
    wsegvp_test (zero real user accounts or production records).
    """
    db = session_factory()
    try:
        roles_by_name: dict[str, Role] = {}
        for role_name, role_desc in _SYSTEM_ROLES:
            role = db.scalar(select(Role).where(Role.name == role_name))
            if role is None:
                role = Role(name=role_name, description=role_desc, is_system=True)
                db.add(role)
                db.flush()
            roles_by_name[role_name] = role

        perms_by_name: dict[str, Permission] = {}
        for perm_name, perm_desc in DEFAULT_PERMISSIONS:
            perm = db.scalar(select(Permission).where(Permission.name == perm_name))
            if perm is None:
                perm = Permission(name=perm_name, description=perm_desc)
                db.add(perm)
                db.flush()
            perms_by_name[perm_name] = perm

        for role_name, perm_names in ROLE_PERMISSION_MAP.items():
            role = roles_by_name.get(role_name)
            if role is None:
                continue
            for perm_name in perm_names:
                perm = perms_by_name.get(perm_name)
                if perm is None:
                    continue
                exists = db.execute(
                    select(role_permissions.c.role_id).where(
                        role_permissions.c.role_id == role.id,
                        role_permissions.c.permission_id == perm.id,
                    )
                ).first()
                if exists is None:
                    db.execute(
                        role_permissions.insert().values(
                            role_id=role.id,
                            permission_id=perm.id,
                        )
                    )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _init_isolated_pg():
    global _TEST_ENGINE, _TEST_SESSION_FACTORY
    if _TEST_ENGINE is not None and _TEST_SESSION_FACTORY is not None:
        return _TEST_ENGINE, _TEST_SESSION_FACTORY

    # Fail closed immediately if TEST_DATABASE_URL is missing or points to wsegvp_db/5432
    test_url = validate_test_database_url(os.getenv("TEST_DATABASE_URL"))
    engine = create_engine(test_url, pool_pre_ping=True, pool_size=15, max_overflow=15)
    verify_connected_test_database(engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    _seed_system_roles_only(session_factory)

    _TEST_ENGINE = engine
    _TEST_SESSION_FACTORY = session_factory
    return engine, session_factory


@pytest.fixture(autouse=True)
def _enforce_isolated_pg_for_pg_suites(request, monkeypatch):
    if not _is_pg_dependent_node(request.node):
        yield
        return

    engine, session_factory = _init_isolated_pg()

    # Rebind app session module AND the requesting test module's SessionLocal symbol
    monkeypatch.setattr(db_session_module, "engine", engine)
    monkeypatch.setattr(db_session_module, "SessionLocal", session_factory)
    if hasattr(request.module, "SessionLocal"):
        monkeypatch.setattr(request.module, "SessionLocal", session_factory)

    def _override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


def pytest_sessionfinish(session, exitstatus):
    global _TEST_ENGINE
    if _TEST_ENGINE is not None:
        _TEST_ENGINE.dispose()
        _TEST_ENGINE = None
