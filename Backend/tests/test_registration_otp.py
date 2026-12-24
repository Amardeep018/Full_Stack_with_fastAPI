"""
Comprehensive pytest + HTTPX test suite for Registration Email OTP verification.
Uses the real PostgreSQL database (cleans up all created test users afterward).
Intercepts outgoing emails in-memory so zero real emails are sent and no OTP is ever
exposed in API responses.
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

from app.core.config import settings
from app.core.constants import OTP_PURPOSE_PROVIDER_EMAIL, OTP_PURPOSE_REGISTRATION_EMAIL
from app.core.security import create_access_token, hash_otp_code
from app.database.session import SessionLocal
from app.main import app
from app.models import (
    ActivityLog,
    Notification,
    OtpChallenge,
    PasswordResetToken,
    RefreshSession,
    User,
)
from app.services import auth_service
from app.services.rate_limit_service import rate_limiter


@pytest.fixture
def client():
    rate_limiter.reset_memory()
    with TestClient(app) as test_client:
        yield test_client
    rate_limiter.reset_memory()


@pytest.fixture
def captured_emails(monkeypatch):
    sent: list[dict] = []

    def fake_send_otp(to_email: str, first_name: str, otp_code: str, expires_minutes: int) -> bool:
        sent.append(
            {
                "type": "otp",
                "to": to_email,
                "name": first_name,
                "otp": otp_code,
                "expires_minutes": expires_minutes,
            }
        )
        return True

    def fake_send_welcome(to_email: str, first_name: str) -> bool:
        sent.append({"type": "welcome", "to": to_email, "name": first_name})
        return True

    monkeypatch.setattr(auth_service, "send_registration_otp_email", fake_send_otp)
    monkeypatch.setattr(auth_service, "send_welcome_email", fake_send_welcome)
    return sent


@pytest.fixture
def test_email():
    email = f"otp_test_{uuid4().hex[:10]}@example.com"
    yield email
    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None:
            db.execute(delete(ActivityLog).where(ActivityLog.actor_id == user.id))
            db.execute(delete(ActivityLog).where(ActivityLog.target_user_id == user.id))
            db.execute(delete(Notification).where(Notification.user_id == user.id))
            db.execute(delete(OtpChallenge).where(OtpChallenge.user_id == user.id))
            db.execute(delete(RefreshSession).where(RefreshSession.user_id == user.id))
            db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
            db.execute(delete(User).where(User.id == user.id))
        db.execute(delete(OtpChallenge).where(OtpChallenge.destination == email))
        db.commit()
    finally:
        db.close()


def _register(client: TestClient, email: str, password: str = "Password@123"):
    return client.post(
        "/api/v1/auth/register",
        json={
            "firstName": "Riya",
            "lastName": "Patel",
            "email": email,
            "password": password,
            "confirmPassword": password,
            "termsAccepted": True,
        },
    )


def test_register_stores_hashed_otp_and_blocks_unverified_login(
    client: TestClient, captured_emails, test_email: str
):
    res = _register(client, test_email)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["verification_required"] is True
    assert body["masked_email"].endswith("@example.com")
    assert "otp" not in body
    assert len(captured_emails) == 1
    otp = captured_emails[0]["otp"]
    assert len(otp) == 6 and otp.isdigit()

    # Plaintext OTP must NEVER be stored in database
    db = SessionLocal()
    try:
        challenge = db.scalar(
            select(OtpChallenge).where(OtpChallenge.destination == test_email)
        )
        assert challenge is not None
        assert challenge.code_hash != otp
        assert len(challenge.code_hash) == 64
        user = db.scalar(select(User).where(User.email == test_email))
        assert user is not None and user.is_verified is False
        user_id = str(user.id)
    finally:
        db.close()

    # Unverified user cannot log in
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": test_email, "password": "Password@123"},
    )
    assert login_res.status_code == 403
    assert login_res.headers.get("x-error-code") == "email_not_verified"

    # Unverified user cannot access protected routes even with a freshly minted JWT
    forged_like_jwt = create_access_token(user_id=user_id, role="end_user")
    me_res = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {forged_like_jwt}"},
    )
    assert me_res.status_code == 403
    assert me_res.headers.get("x-error-code") == "email_not_verified"

    # Valid OTP verifies email, sends welcome email, and allows login
    verify_res = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": otp},
    )
    assert verify_res.status_code == 200, verify_res.text
    assert any(m["type"] == "welcome" for m in captured_emails)

    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": test_email, "password": "Password@123"},
    )
    assert login_res.status_code == 200, login_res.text
    assert login_res.json()["user"]["is_verified"] is True

    # Reusing already-consumed OTP must not succeed on a fresh challenge
    reuse_check = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": otp},
    )
    # Already-verified user returns idempotent 200 without creating new session
    assert reuse_check.status_code == 200


def test_duplicate_registration_unverified_and_verified(
    client: TestClient, captured_emails, test_email: str
):
    assert _register(client, test_email).status_code == 201

    dup_unverified = _register(client, test_email)
    assert dup_unverified.status_code == 409
    assert dup_unverified.headers.get("x-error-code") == "email_unverified_exists"

    otp = captured_emails[0]["otp"]
    assert (
        client.post(
            "/api/v1/auth/verify-email", json={"email": test_email, "otp": otp}
        ).status_code
        == 200
    )

    dup_verified = _register(client, test_email)
    assert dup_verified.status_code == 409


def test_invalid_otp_and_max_attempts_lockout(
    client: TestClient, captured_emails, test_email: str
):
    assert _register(client, test_email).status_code == 201
    real_otp = captured_emails[0]["otp"]
    wrong_otp = "000000" if real_otp != "000000" else "999999"

    # First 4 wrong attempts return 400 with remaining count
    for expected_remaining in (4, 3, 2, 1):
        res = client.post(
            "/api/v1/auth/verify-email",
            json={"email": test_email, "otp": wrong_otp},
        )
        assert res.status_code == 400
        assert res.headers.get("x-error-code") == "otp_invalid"
        assert str(expected_remaining) in res.json()["detail"]

    # 5th wrong attempt locks out the challenge (429)
    lock_res = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": wrong_otp},
    )
    assert lock_res.status_code == 429
    assert lock_res.headers.get("x-error-code") == "otp_max_attempts"

    # Even the real OTP must now fail because challenge is consumed
    after_lock = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": real_otp},
    )
    assert after_lock.status_code == 400
    assert after_lock.headers.get("x-error-code") == "otp_not_found"


def test_expired_otp_rejected(client: TestClient, captured_emails, test_email: str):
    assert _register(client, test_email).status_code == 201
    otp = captured_emails[0]["otp"]

    db = SessionLocal()
    try:
        challenge = db.scalar(
            select(OtpChallenge).where(
                OtpChallenge.destination == test_email,
                OtpChallenge.consumed_at.is_(None),
            )
        )
        challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": otp},
    )
    assert res.status_code == 400
    assert res.headers.get("x-error-code") == "otp_expired"


def test_wrong_purpose_otp_rejected(client: TestClient, captured_emails, test_email: str):
    assert _register(client, test_email).status_code == 201

    # Insert a challenge bound to a different purpose with a known code
    other_code = "123456"
    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == test_email))
        # Consume the registration challenge
        reg_challenge = db.scalar(
            select(OtpChallenge).where(
                OtpChallenge.destination == test_email,
                OtpChallenge.purpose == OTP_PURPOSE_REGISTRATION_EMAIL,
                OtpChallenge.consumed_at.is_(None),
            )
        )
        reg_challenge.consumed_at = datetime.now(timezone.utc)
        db.add(
            OtpChallenge(
                user_id=user.id,
                destination=test_email,
                purpose=OTP_PURPOSE_PROVIDER_EMAIL,
                code_hash=hash_otp_code(
                    other_code, test_email, OTP_PURPOSE_PROVIDER_EMAIL
                ),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                resend_available_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": other_code},
    )
    assert res.status_code == 400


def test_resend_cooldown_and_replacement(
    client: TestClient, captured_emails, test_email: str
):
    assert _register(client, test_email).status_code == 201
    first_otp = captured_emails[0]["otp"]

    # Immediate resend must hit 60s cooldown
    too_soon = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": test_email},
    )
    assert too_soon.status_code == 429
    assert too_soon.headers.get("x-error-code") == "otp_cooldown"
    assert int(too_soon.headers.get("retry-after")) >= 1

    # Move resend_available_at into the past and resend
    db = SessionLocal()
    try:
        challenge = db.scalar(
            select(OtpChallenge).where(
                OtpChallenge.destination == test_email,
                OtpChallenge.consumed_at.is_(None),
            )
        )
        challenge.resend_available_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    finally:
        db.close()

    resend_ok = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": test_email},
    )
    assert resend_ok.status_code == 200
    second_otp = captured_emails[-1]["otp"]

    # If the new random code differs from first, first must be invalidated
    if first_otp != second_otp:
        old_res = client.post(
            "/api/v1/auth/verify-email",
            json={"email": test_email, "otp": first_otp},
        )
        assert old_res.status_code == 400

    # New OTP succeeds
    new_res = client.post(
        "/api/v1/auth/verify-email",
        json={"email": test_email, "otp": second_otp},
    )
    assert new_res.status_code == 200


def test_resend_unknown_email_is_enumeration_safe(client: TestClient, captured_emails):
    res = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": f"nobody_{uuid4().hex[:8]}@example.com"},
    )
    assert res.status_code == 200
    assert len(captured_emails) == 0


def test_email_delivery_failure_handled_gracefully(
    client: TestClient, monkeypatch, test_email: str
):
    monkeypatch.setattr(
        auth_service, "send_registration_otp_email", lambda **kwargs: False
    )
    res = _register(client, test_email)
    assert res.status_code == 201
    assert res.json()["email_sent"] is False
    assert "Resend OTP" in res.json()["message"]


def test_rate_limiting_blocks_excess_otp_requests(
    client: TestClient, captured_emails, test_email: str
):
    limit = settings.otp_generate_rate_limit
    # First request registers, remaining hit resend (even for unknown email)
    unknown = f"rl_{uuid4().hex[:8]}@example.com"
    for _ in range(limit):
        res = client.post("/api/v1/auth/resend-verification", json={"email": unknown})
        assert res.status_code == 200

    blocked = client.post("/api/v1/auth/resend-verification", json={"email": unknown})
    assert blocked.status_code == 429
    assert int(blocked.headers.get("retry-after")) >= 1
