"""
Isolated unit and API tests for Phase 5:
- M-5: Provider ownership locking & lock-order verification in service operations
- M-6: Email log sanitization for OTP, password reset, dev fallback, and SMTP errors

Zero connections or writes to the live PostgreSQL database, zero real SMTP calls.
"""

from datetime import datetime, timezone
from decimal import Decimal
import logging
import os
import sys
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api import deps as api_deps
from app.api.deps import get_current_user
from app.api.v1.endpoints import providers as providers_endpoint
from app.core import email as email_module
from app.core.config import settings
from app.database.session import get_db
from app.main import app
from app.models.provider_resource import ProviderResource
from app.models.service import Service
from app.models.service_resource import ServiceResource
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.services import provider_service, resource_service


_SQLITE_DDL = [
    """
    CREATE TABLE users (
        id CHAR(32) PRIMARY KEY,
        first_name VARCHAR(100) NOT NULL,
        last_name VARCHAR(100) NOT NULL,
        email VARCHAR(255) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        is_verified BOOLEAN NOT NULL DEFAULT 1,
        email_verified_at DATETIME,
        is_suspended BOOLEAN NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE vendor_profiles (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) REFERENCES users(id),
        application_id CHAR(32),
        business_name VARCHAR(160) NOT NULL,
        contact_person VARCHAR(160),
        email VARCHAR(255),
        phone VARCHAR(30),
        service_category VARCHAR(100) NOT NULL DEFAULT 'Venue',
        business_location VARCHAR(200),
        business_description TEXT,
        timezone VARCHAR(64),
        rating_avg NUMERIC(3,2) NOT NULL DEFAULT 0,
        rating_count INTEGER NOT NULL DEFAULT 0,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE provider_resources (
        id CHAR(32) PRIMARY KEY,
        provider_id CHAR(32) NOT NULL REFERENCES vendor_profiles(id),
        name VARCHAR(150) NOT NULL,
        resource_type VARCHAR(50) NOT NULL DEFAULT 'general',
        description TEXT,
        slot_interval_minutes INTEGER,
        is_default BOOLEAN NOT NULL DEFAULT 0,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE services (
        id CHAR(32) PRIMARY KEY,
        provider_id CHAR(32) NOT NULL REFERENCES vendor_profiles(id),
        title VARCHAR(160) NOT NULL,
        category VARCHAR(100) NOT NULL DEFAULT 'Venue',
        description TEXT,
        price NUMERIC(12,2) NOT NULL DEFAULT 0,
        duration_minutes INTEGER,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE service_resources (
        service_id CHAR(32) NOT NULL REFERENCES services(id),
        resource_id CHAR(32) NOT NULL REFERENCES provider_resources(id),
        provider_id CHAR(32) NOT NULL REFERENCES vendor_profiles(id),
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (service_id, resource_id)
    )
    """,
    """
    CREATE TABLE activity_logs (
        id CHAR(32) PRIMARY KEY,
        action_type VARCHAR(60) NOT NULL,
        title VARCHAR(160) NOT NULL,
        description TEXT,
        actor_id CHAR(32),
        target_user_id CHAR(32),
        provider_id CHAR(32),
        entity_type VARCHAR(60),
        entity_id CHAR(32),
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


@pytest.fixture
def ownership_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        for ddl in _SQLITE_DDL:
            conn.exec_driver_sql(ddl)

    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime(2026, 12, 29, 6, 0, 0, tzinfo=timezone.utc)

    seed_db = Session()
    owner = User(
        id=uuid4(), first_name="Owner", last_name="One", email="owner@example.com",
        password_hash="x", is_active=True, is_verified=True, is_suspended=False,
        created_at=now, updated_at=now,
    )
    other = User(
        id=uuid4(), first_name="Other", last_name="User", email="other@example.com",
        password_hash="x", is_active=True, is_verified=True, is_suspended=False,
        created_at=now, updated_at=now,
    )
    admin = User(
        id=uuid4(), first_name="Super", last_name="Admin", email="admin@example.com",
        password_hash="x", is_active=True, is_verified=True, is_suspended=False,
        created_at=now, updated_at=now,
    )
    vendor = VendorProfile(
        id=uuid4(), user_id=owner.id, business_name="Royal Hall",
        service_category="Venue", timezone="Asia/Kolkata", is_active=True,
        created_at=now, updated_at=now,
    )
    res1 = ProviderResource(
        id=uuid4(), provider_id=vendor.id, name="Hall A", resource_type="hall",
        slot_interval_minutes=30, is_default=True, is_active=True,
        created_at=now, updated_at=now,
    )
    svc = Service(
        id=uuid4(), provider_id=vendor.id, title="Wedding Package",
        category="Venue", price=Decimal("25000.00"), duration_minutes=180,
        is_active=True, created_at=now, updated_at=now,
    )
    seed_db.add_all([owner, other, admin, vendor, res1, svc])
    seed_db.commit()
    ids = {
        "owner_id": owner.id,
        "other_id": other.id,
        "admin_id": admin.id,
        "vendor_id": vendor.id,
        "resource_id": res1.id,
        "service_id": svc.id,
    }
    seed_db.close()

    yield {
        "engine": engine,
        "Session": Session,
        **ids,
    }
    engine.dispose()


# ---------------------------------------------------------------------------
# M-5: Provider Ownership Locking & Race-Condition Tests
# ---------------------------------------------------------------------------


def test_ownership_transfer_race_blocked_on_update_and_delete(ownership_env):
    Session = ownership_env["Session"]
    owner_id = ownership_env["owner_id"]
    other_id = ownership_env["other_id"]
    vendor_id = ownership_env["vendor_id"]
    service_id = ownership_env["service_id"]

    # Session A loads stale service & vendor profile BEFORE ownership transfers
    db_a = Session()
    stale_service = db_a.get(Service, service_id)
    stale_vendor = db_a.get(VendorProfile, vendor_id)
    assert stale_vendor.user_id == owner_id

    # Session B transfers provider ownership to `other_id` and commits
    db_b = Session()
    vp_b = db_b.get(VendorProfile, vendor_id)
    vp_b.user_id = other_id
    db_b.commit()
    db_b.close()

    # Session A (still holding stale identity-map objects!) attempts edit, delete, create
    # populate_existing=True under the vendor_profiles lock MUST see fresh user_id=other_id
    with pytest.raises(PermissionError, match="own services"):
        provider_service.update_service(
            db=db_a,
            service=stale_service,
            updates={"title": "Hijacked Title"},
            actor_id=owner_id,
            is_super_admin=False,
        )

    with pytest.raises(PermissionError, match="own services"):
        provider_service.delete_service(
            db=db_a,
            service=stale_service,
            actor_id=owner_id,
            is_super_admin=False,
        )

    with pytest.raises(PermissionError, match="own provider profile"):
        provider_service.create_service(
            db=db_a,
            provider=stale_vendor,
            title="Unauthorized Service",
            category="Venue",
            description=None,
            price=Decimal("5000.00"),
            actor_id=owner_id,
            is_super_admin=False,
        )

    # Confirm service title and existence were NOT altered
    db_check = Session()
    fresh_svc = db_check.get(Service, service_id)
    assert fresh_svc is not None
    assert fresh_svc.title == "Wedding Package"
    db_check.close()
    db_a.close()


def test_lock_ordering_and_authorized_service_crud(ownership_env):
    engine = ownership_env["engine"]
    Session = ownership_env["Session"]
    owner_id = ownership_env["owner_id"]
    admin_id = ownership_env["admin_id"]
    other_id = ownership_env["other_id"]
    vendor_id = ownership_env["vendor_id"]
    resource_id = ownership_env["resource_id"]
    service_id = ownership_env["service_id"]

    statements: list[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lower())

    db = Session()
    event.listen(engine, "before_cursor_execute", _capture)
    try:
        svc = db.get(Service, service_id)
        updated = provider_service.update_service(
            db=db,
            service=svc,
            updates={"title": "Updated Royal Package", "resource_ids": [resource_id]},
            actor_id=owner_id,
            is_super_admin=False,
        )
        assert updated.title == "Updated Royal Package"
    finally:
        event.remove(engine, "before_cursor_execute", _capture)

    # Verify strict lock acquisition order: vendor_profiles -> provider_resources -> services
    vp_idx = next(i for i, s in enumerate(statements) if "from vendor_profiles" in s)
    pr_idx = next(i for i, s in enumerate(statements) if "from provider_resources" in s)
    sv_idx = next(
        i for i, s in enumerate(statements) if "from services" in s and i > pr_idx
    )
    assert vp_idx < pr_idx < sv_idx

    # Super Admin can delete across providers
    svc_for_admin = db.get(Service, service_id)
    provider_service.delete_service(
        db=db,
        service=svc_for_admin,
        actor_id=admin_id,
        is_super_admin=True,
    )
    assert db.get(Service, service_id) is None

    # resource_service rejects non-owner atomically under lock
    with pytest.raises(resource_service.ResourceServiceError) as exc_info:
        resource_service.update_provider_resource(
            db=db,
            user_id=other_id,
            resource_id=resource_id,
            updates={"name": "Hijacked Hall"},
        )
    assert exc_info.value.status_code == 404
    assert db.get(VendorProfile, vendor_id).user_id == owner_id
    db.close()


def test_api_non_owner_cannot_edit_or_delete_service(ownership_env, monkeypatch):
    Session = ownership_env["Session"]
    other_id = ownership_env["other_id"]
    service_id = ownership_env["service_id"]

    db = Session()

    def _override_db():
        yield db

    def _override_user():
        return db.get(User, other_id)

    monkeypatch.setattr(
        api_deps,
        "get_user_role_names",
        lambda _db, _uid: ["service_provider"],
    )
    monkeypatch.setattr(
        providers_endpoint,
        "get_user_role_names",
        lambda _db, _uid: ["service_provider"],
    )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    try:
        client = TestClient(app)
        patch_res = client.patch(
            f"/api/v1/providers/services/{service_id}",
            json={"title": "Cross Provider Edit"},
        )
        assert patch_res.status_code == 403

        del_res = client.delete(f"/api/v1/providers/services/{service_id}")
        assert del_res.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        db.close()


def test_service_provider_mismatch_detected_after_service_lock(ownership_env):
    Session = ownership_env["Session"]
    owner_id = ownership_env["owner_id"]
    other_id = ownership_env["other_id"]
    service_id = ownership_env["service_id"]

    db_a = Session()
    stale_service = db_a.get(Service, service_id)
    original_provider_id = stale_service.provider_id

    # Create a second vendor profile and move service ownership in Session B
    db_b = Session()
    now = datetime(2026, 12, 29, 6, 0, 0, tzinfo=timezone.utc)
    vendor2 = VendorProfile(
        id=uuid4(), user_id=other_id, business_name="Second Hall",
        service_category="Venue", is_active=True, created_at=now, updated_at=now,
    )
    db_b.add(vendor2)
    db_b.flush()
    svc_b = db_b.get(Service, service_id)
    svc_b.provider_id = vendor2.id
    db_b.commit()
    db_b.close()

    # Session A locked vendor1 (owned by owner_id), then sees locked_service.provider_id != vendor1.id
    assert stale_service.provider_id == original_provider_id
    with pytest.raises(PermissionError, match="ownership changed"):
        provider_service.update_service(
            db=db_a,
            service=stale_service,
            updates={"title": "Should Fail"},
            actor_id=owner_id,
            is_super_admin=False,
        )

    db_a.close()


# ---------------------------------------------------------------------------
# M-6: Email Log Security Tests
# ---------------------------------------------------------------------------


def test_dev_fallback_never_logs_otp_reset_token_url_body_or_raw_email(caplog, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "smtp_host", None)
    monkeypatch.setattr(settings, "smtp_from_email", None)

    raw_email = "secret.user@gmail.com"
    otp_code = "849271"
    reset_token = "reset-secret-token-9876543210"

    with caplog.at_level(logging.DEBUG, logger="wsegvp.email"):
        assert email_module.send_registration_otp_email(raw_email, "Asha", otp_code, 5) is True
        assert email_module.send_provider_otp_email(raw_email, "Asha", "Royal Hall", "135792", 5) is True
        assert email_module.send_password_reset_email(raw_email, "Asha", reset_token) is True

    combined = caplog.text
    assert otp_code not in combined
    assert "135792" not in combined
    assert reset_token not in combined
    assert "reset-password?token=" not in combined
    assert raw_email not in combined
    assert "verification code is" not in combined.lower()

    # Structured metadata IS still logged
    assert "event=registration_otp" in combined
    assert "event=provider_otp" in combined
    assert "event=password_reset" in combined
    assert "status=unconfigured_dev" in combined
    assert "se***@gmail.com" in combined


def test_prod_unconfigured_email_returns_false_with_safe_log(caplog, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "smtp_host", None)
    monkeypatch.setattr(settings, "smtp_from_email", None)

    raw_email = "alice.prod@gmail.com"
    with caplog.at_level(logging.DEBUG, logger="wsegvp.email"):
        sent = email_module.send_registration_otp_email(raw_email, "Alice", "246810", 5)

    assert sent is False
    assert "246810" not in caplog.text
    assert raw_email not in caplog.text
    assert "status=unconfigured_prod" in caplog.text


def test_smtp_success_and_failure_never_log_credentials_or_body(caplog, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.net")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_from_email", "noreply@example.net")
    monkeypatch.setattr(settings, "smtp_username", "smtp-user")
    monkeypatch.setattr(settings, "smtp_password", "super-secret-smtp-password")
    monkeypatch.setattr(settings, "smtp_use_tls", True)

    raw_email = "bob.client@gmail.com"
    otp_code = "607182"
    sent_messages = []

    fake_server = MagicMock()
    fake_server.__enter__.return_value = fake_server
    fake_server.send_message.side_effect = lambda msg: sent_messages.append(msg)

    with patch.object(email_module.smtplib, "SMTP", return_value=fake_server):
        with caplog.at_level(logging.DEBUG, logger="wsegvp.email"):
            ok = email_module.send_registration_otp_email(raw_email, "Bob", otp_code, 5)

    assert ok is True
    assert len(sent_messages) == 1
    assert otp_code in sent_messages[0].get_body(preferencelist=("plain",)).get_content()
    assert otp_code not in caplog.text
    assert "super-secret-smtp-password" not in caplog.text
    assert raw_email not in caplog.text
    assert "status=sent" in caplog.text

    # Simulate SMTP auth failure whose exception text contains credentials & payload
    caplog.clear()
    failing_server = MagicMock()
    failing_server.__enter__.return_value = failing_server
    failing_server.login.side_effect = RuntimeError(
        "AUTH failed for super-secret-smtp-password with body 607182"
    )

    with patch.object(email_module.smtplib, "SMTP", return_value=failing_server):
        with caplog.at_level(logging.DEBUG, logger="wsegvp.email"):
            ok_fail = email_module.send_registration_otp_email(raw_email, "Bob", otp_code, 5)

    assert ok_fail is False
    assert "super-secret-smtp-password" not in caplog.text
    assert otp_code not in caplog.text
    assert raw_email not in caplog.text
    assert "status=failed" in caplog.text
    assert "error_type=RuntimeError" in caplog.text
