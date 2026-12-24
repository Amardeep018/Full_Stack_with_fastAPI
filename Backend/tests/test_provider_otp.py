"""
Pytest suite for Service Provider Registration Email OTP verification.
Verifies strict separation between email verification and Moderator/Admin approval,
cross-purpose OTP rejection, cooldown, rate limiting, and cleanup.
"""

from datetime import datetime, timedelta, timezone
import os
import sys
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import (
    OTP_PURPOSE_PROVIDER_EMAIL,
    OTP_PURPOSE_REGISTRATION_EMAIL,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
)
from app.core.security import hash_otp_code, hash_password
from app.database.session import SessionLocal
from app.main import app
from app.models import (
    ActivityLog,
    Notification,
    OtpChallenge,
    ProviderApplication,
    RefreshSession,
    Role,
    User,
    VendorProfile,
    user_roles,
)
from app.services import provider_service
from app.services.rate_limit_service import rate_limiter


@pytest.fixture
def client():
    rate_limiter.reset_memory()
    with TestClient(app) as test_client:
        yield test_client
    rate_limiter.reset_memory()


@pytest.fixture
def captured_provider_emails(monkeypatch):
    sent: list[dict] = []

    def fake_send_otp(
        to_email: str,
        contact_person: str,
        business_name: str,
        otp_code: str,
        expires_minutes: int,
    ) -> bool:
        sent.append(
            {
                "type": "otp",
                "to": to_email,
                "business": business_name,
                "otp": otp_code,
            }
        )
        return True

    def fake_verified(to_email: str, contact_person: str, business_name: str) -> bool:
        sent.append({"type": "verified", "to": to_email, "business": business_name})
        return True

    monkeypatch.setattr(provider_service, "send_provider_otp_email", fake_send_otp)
    monkeypatch.setattr(
        provider_service, "send_provider_application_verified_email", fake_verified
    )
    return sent


@pytest.fixture
def test_context():
    tag = uuid4().hex[:8]
    prov_email = f"prov_otp_{tag}@example.com"
    admin_email = f"prov_admin_{tag}@example.com"

    db = SessionLocal()
    try:
        admin = User(
            first_name="Admin",
            last_name="Reviewer",
            email=admin_email,
            password_hash=hash_password("AdminPass@123"),
            is_active=True,
            is_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        prov_user = User(
            first_name="Karan",
            last_name="Mehta",
            email=prov_email,
            password_hash=hash_password("ProvPass@123"),
            is_active=True,
            is_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add_all([admin, prov_user])
        db.flush()
        sa_role = db.scalar(select(Role).where(Role.name == ROLE_SUPER_ADMIN))
        db.execute(user_roles.insert().values(user_id=admin.id, role_id=sa_role.id))
        db.commit()
    finally:
        db.close()

    yield {"prov_email": prov_email, "admin_email": admin_email, "tag": tag}

    db = SessionLocal()
    try:
        user_ids = list(
            db.scalars(
                select(User.id).where(User.email.in_([prov_email, admin_email]))
            ).all()
        )
        vendor_ids = list(
            db.scalars(
                select(VendorProfile.id).where(VendorProfile.email == prov_email)
            ).all()
        )
        if user_ids:
            db.execute(delete(ActivityLog).where(ActivityLog.actor_id.in_(user_ids)))
            db.execute(delete(ActivityLog).where(ActivityLog.target_user_id.in_(user_ids)))
            db.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
            db.execute(delete(RefreshSession).where(RefreshSession.user_id.in_(user_ids)))
        if vendor_ids:
            db.execute(delete(ActivityLog).where(ActivityLog.provider_id.in_(vendor_ids)))
            db.execute(delete(VendorProfile).where(VendorProfile.id.in_(vendor_ids)))
        db.execute(
            delete(OtpChallenge).where(OtpChallenge.destination == prov_email)
        )
        db.execute(
            delete(ProviderApplication).where(ProviderApplication.email == prov_email)
        )
        if user_ids:
            db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()
    finally:
        db.close()


def _submit_application(client: TestClient, email: str, tag: str):
    return client.post(
        "/api/v1/providers/applications",
        json={
            "businessName": f"Royal Events {tag}",
            "contactPerson": "Karan Mehta",
            "email": email,
            "phone": "+919876543210",
            "serviceCategory": "Venue",
            "businessLocation": "Udaipur, Rajasthan",
            "businessDescription": "Heritage wedding venue offering complete event planning and catering.",
            "termsAccepted": True,
        },
    )


def _admin_headers(client: TestClient, admin_email: str):
    res = client.post(
        "/api/v1/auth/login",
        json={"email": admin_email, "password": "AdminPass@123"},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_provider_otp_flow_and_separate_approval(
    client: TestClient, captured_provider_emails, test_context
):
    prov_email = test_context["prov_email"]
    admin_email = test_context["admin_email"]
    tag = test_context["tag"]

    # 1. Submit application -> pending + email_verified=False + hashed OTP
    res = _submit_application(client, prov_email, tag)
    assert res.status_code == 201, res.text
    app_data = res.json()
    app_id = app_data["id"]
    assert app_data["status"] == "pending"
    assert app_data["email_verified"] is False
    assert app_data["verification_required"] is True
    assert "otp" not in app_data
    otp = captured_provider_emails[0]["otp"]

    # 2. Duplicate unverified application -> 409 email_unverified_exists
    dup = _submit_application(client, prov_email, tag)
    assert dup.status_code == 409
    assert dup.headers.get("x-error-code") == "email_unverified_exists"

    # 3. Admin CANNOT approve before email is verified
    headers = _admin_headers(client, admin_email)
    approve_early = client.patch(
        f"/api/v1/providers/applications/{app_id}/review",
        json={"decision": "approved"},
        headers=headers,
    )
    assert approve_early.status_code == 400
    assert "email address is verified" in approve_early.json()["detail"].lower()

    # 4. Resend hits 60s cooldown
    cooldown_res = client.post(
        "/api/v1/providers/applications/resend-verification",
        json={"email": prov_email},
    )
    assert cooldown_res.status_code == 429
    assert cooldown_res.headers.get("x-error-code") == "otp_cooldown"

    # 5. Valid OTP marks email_verified=True but keeps status='pending' & NO provider role
    verify_res = client.post(
        "/api/v1/providers/applications/verify-email",
        json={"email": prov_email, "otp": otp},
    )
    assert verify_res.status_code == 200, verify_res.text
    verified = verify_res.json()
    assert verified["email_verified"] is True
    assert verified["status"] == "pending"
    assert any(m["type"] == "verified" for m in captured_provider_emails)

    db = SessionLocal()
    try:
        vendor_exists = db.scalar(
            select(VendorProfile).where(VendorProfile.email == prov_email)
        )
        assert vendor_exists is None  # NOT auto-approved!
        prov_u = db.scalar(select(User).where(User.email == prov_email))
        role_names = list(
            db.scalars(
                select(Role.name)
                .join(user_roles, Role.id == user_roles.c.role_id)
                .where(user_roles.c.user_id == prov_u.id)
            ).all()
        )
        assert ROLE_SERVICE_PROVIDER not in role_names
    finally:
        db.close()

    # 6. NOW admin approval succeeds and creates VendorProfile + assigns role
    approve_ok = client.patch(
        f"/api/v1/providers/applications/{app_id}/review",
        json={"decision": "approved"},
        headers=headers,
    )
    assert approve_ok.status_code == 200, approve_ok.text
    assert approve_ok.json()["status"] == "approved"

    db = SessionLocal()
    try:
        vendor = db.scalar(
            select(VendorProfile).where(VendorProfile.email == prov_email)
        )
        assert vendor is not None
        prov_u = db.scalar(select(User).where(User.email == prov_email))
        role_names = list(
            db.scalars(
                select(Role.name)
                .join(user_roles, Role.id == user_roles.c.role_id)
                .where(user_roles.c.user_id == prov_u.id)
            ).all()
        )
        assert ROLE_SERVICE_PROVIDER in role_names
    finally:
        db.close()


def test_cross_purpose_otp_cannot_verify_provider(
    client: TestClient, captured_provider_emails, test_context
):
    prov_email = test_context["prov_email"]
    tag = test_context["tag"]

    assert _submit_application(client, prov_email, tag).status_code == 201

    wrong_purpose_code = "654321"
    db = SessionLocal()
    try:
        prov_u = db.scalar(select(User).where(User.email == prov_email))
        active = db.scalar(
            select(OtpChallenge).where(
                OtpChallenge.destination == prov_email,
                OtpChallenge.purpose == OTP_PURPOSE_PROVIDER_EMAIL,
                OtpChallenge.consumed_at.is_(None),
            )
        )
        active.consumed_at = datetime.now(timezone.utc)
        db.add(
            OtpChallenge(
                user_id=prov_u.id,
                destination=prov_email,
                purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
                code_hash=hash_otp_code(
                    wrong_purpose_code, prov_email, OTP_PURPOSE_REGISTRATION_EMAIL
                ),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                resend_available_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/v1/providers/applications/verify-email",
        json={"email": prov_email, "otp": wrong_purpose_code},
    )
    assert res.status_code == 400


def test_provider_resend_unknown_email_enumeration_safe(
    client: TestClient, captured_provider_emails
):
    res = client.post(
        "/api/v1/providers/applications/resend-verification",
        json={"email": f"unknown_{uuid4().hex[:8]}@example.com"},
    )
    assert res.status_code == 200
    assert len(captured_provider_emails) == 0
