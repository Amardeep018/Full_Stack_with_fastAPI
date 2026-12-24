"""
End-to-end smoke test for the WSEGVP FastAPI backend.
Uses only Python standard library + installed backend packages (zero extra deps).
Starts Uvicorn on a temporary local port, exercises all major flows across
roles, asserts expected HTTP statuses & payloads, and cleans up test rows.
"""

from datetime import date, timedelta
import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from uuid import uuid4

from sqlalchemy import delete, select

# Ensure Backend/ is on sys.path when invoked from anywhere
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import ROLE_SUPER_ADMIN
from app.core.security import generate_opaque_token, hash_token
from app.database.session import SessionLocal
from app.models import (
    ActivityLog,
    Booking,
    Event,
    Notification,
    PasswordResetToken,
    ProviderApplication,
    RefreshSession,
    ReportedIssue,
    Review,
    Role,
    SavedVendor,
    Service,
    User,
    VendorProfile,
    user_roles,
)

BASE_URL = "http://127.0.0.1:8019"
API = f"{BASE_URL}/api/v1"


class ApiClient:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.token: str | None = None

    def request(self, method: str, url: str, data: dict | None = None):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"raw": raw}
            return err.code, parsed


def wait_for_server(timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("Test server did not start in time")


def cleanup(tag: str, created_user_emails: list[str], created_app_emails: list[str]):
    db = SessionLocal()
    try:
        user_ids = list(
            db.scalars(
                select(User.id).where(User.email.in_(created_user_emails))
            ).all()
        )
        provider_ids = list(
            db.scalars(
                select(VendorProfile.id).where(
                    VendorProfile.email.in_(created_app_emails)
                )
            ).all()
        )
        app_ids = list(
            db.scalars(
                select(ProviderApplication.id).where(
                    ProviderApplication.email.in_(created_app_emails)
                )
            ).all()
        )

        if user_ids:
            db.execute(delete(ActivityLog).where(ActivityLog.actor_id.in_(user_ids)))
            db.execute(delete(ActivityLog).where(ActivityLog.target_user_id.in_(user_ids)))
            db.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
            db.execute(delete(ReportedIssue).where(ReportedIssue.reporter_id.in_(user_ids)))
            db.execute(delete(Review).where(Review.user_id.in_(user_ids)))
            db.execute(delete(Booking).where(Booking.user_id.in_(user_ids)))
            db.execute(delete(SavedVendor).where(SavedVendor.user_id.in_(user_ids)))
            db.execute(delete(Event).where(Event.user_id.in_(user_ids)))
            db.execute(delete(RefreshSession).where(RefreshSession.user_id.in_(user_ids)))
            db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id.in_(user_ids)))

        if provider_ids:
            db.execute(delete(ActivityLog).where(ActivityLog.provider_id.in_(provider_ids)))
            db.execute(delete(Service).where(Service.provider_id.in_(provider_ids)))
            db.execute(delete(Booking).where(Booking.provider_id.in_(provider_ids)))
            db.execute(delete(VendorProfile).where(VendorProfile.id.in_(provider_ids)))

        if app_ids:
            db.execute(delete(ProviderApplication).where(ProviderApplication.id.in_(app_ids)))

        if user_ids:
            db.execute(delete(User).where(User.id.in_(user_ids)))

        db.commit()
    finally:
        db.close()


def main():
    tag = uuid4().hex[:8]
    customer_email = f"cust_{tag}@example.com"
    provider_email = f"prov_{tag}@example.com"
    admin_email = f"admin_{tag}@example.com"
    created_users = [customer_email, provider_email, admin_email]
    created_apps = [provider_email]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8019",
            "--log-level",
            "warning",
        ],
        cwd=BACKEND_DIR,
    )

    try:
        wait_for_server()
        print("1. Health check OK")
        c = ApiClient()
        status_code, body = c.request("GET", f"{BASE_URL}/health")
        assert status_code == 200 and body["database"] == "connected", body

        # Register customer
        status_code, body = c.request(
            "POST",
            f"{API}/auth/register",
            {
                "firstName": "Aarav",
                "lastName": "Sharma",
                "email": customer_email,
                "password": "Password@123",
                "confirmPassword": "Password@123",
                "termsAccepted": True,
            },
        )
        assert status_code == 201, f"register failed: {status_code} {body}"

        # Duplicate register -> 409
        status_code, _ = c.request(
            "POST",
            f"{API}/auth/register",
            {
                "firstName": "Aarav",
                "lastName": "Sharma",
                "email": customer_email,
                "password": "Password@123",
                "confirmPassword": "Password@123",
                "termsAccepted": True,
            },
        )
        assert status_code == 409, f"duplicate register expected 409 got {status_code}"

        # Login customer + cookie refresh rotation
        status_code, body = c.request(
            "POST",
            f"{API}/auth/login",
            {"email": customer_email, "password": "Password@123", "rememberMe": True},
        )
        assert status_code == 200 and body["access_token"], body
        assert body["user"]["role"] == "End User", body
        c.token = body["access_token"]

        status_code, body = c.request("GET", f"{API}/auth/me")
        assert status_code == 200 and body["email"] == customer_email, body

        status_code, body = c.request("POST", f"{API}/auth/refresh")
        assert status_code == 200 and body["access_token"], body
        c.token = body["access_token"]
        print("2. Auth register / login / me / refresh rotation OK")

        # Categories endpoint
        status_code, body = c.request("GET", f"{API}/providers/categories")
        assert status_code == 200 and "Venue" in body["categories"], body

        # Register provider user + submit application
        p = ApiClient()
        status_code, _ = p.request(
            "POST",
            f"{API}/auth/register",
            {
                "firstName": "Priya",
                "lastName": "Verma",
                "email": provider_email,
                "password": "Password@123",
                "confirmPassword": "Password@123",
                "termsAccepted": True,
            },
        )
        assert status_code == 201
        status_code, app_body = p.request(
            "POST",
            f"{API}/providers/applications",
            {
                "businessName": f"Royal Palace {tag}",
                "contactPerson": "Priya Verma",
                "email": provider_email,
                "phone": "+919876543210",
                "serviceCategory": "Venue",
                "businessLocation": "Jaipur, Rajasthan",
                "businessDescription": "Luxury heritage wedding venue with full catering and decoration support.",
                "termsAccepted": True,
            },
        )
        assert status_code == 201 and app_body["status"] == "pending", app_body
        application_id = app_body["id"]

        # Duplicate pending application -> 409
        status_code, _ = p.request(
            "POST",
            f"{API}/providers/applications",
            {
                "businessName": f"Royal Palace {tag}",
                "contactPerson": "Priya Verma",
                "email": provider_email,
                "phone": "+919876543210",
                "serviceCategory": "Venue",
                "businessLocation": "Jaipur, Rajasthan",
                "businessDescription": "Luxury heritage wedding venue with full catering and decoration support.",
                "termsAccepted": True,
            },
        )
        assert status_code == 409

        # Customer forbidden from viewing applications
        status_code, _ = c.request("GET", f"{API}/providers/applications")
        assert status_code == 403, f"RBAC expected 403 got {status_code}"

        # Register & promote temp super_admin directly in DB
        a = ApiClient()
        status_code, _ = a.request(
            "POST",
            f"{API}/auth/register",
            {
                "firstName": "Admin",
                "lastName": "Tester",
                "email": admin_email,
                "password": "Password@123",
                "confirmPassword": "Password@123",
                "termsAccepted": True,
            },
        )
        assert status_code == 201
        db = SessionLocal()
        try:
            admin_u = db.scalar(select(User).where(User.email == admin_email))
            sa_role = db.scalar(select(Role).where(Role.name == ROLE_SUPER_ADMIN))
            db.execute(user_roles.insert().values(user_id=admin_u.id, role_id=sa_role.id))
            db.commit()
        finally:
            db.close()

        status_code, body = a.request(
            "POST",
            f"{API}/auth/login",
            {"email": admin_email, "password": "Password@123"},
        )
        assert status_code == 200 and body["user"]["role"] == "Super Admin", body
        a.token = body["access_token"]

        # Admin approves provider application
        status_code, rev_body = a.request(
            "PATCH",
            f"{API}/providers/applications/{application_id}/review",
            {"decision": "approved"},
        )
        assert status_code == 200 and rev_body["status"] == "approved", rev_body

        # Provider logs in and now has Service Provider role + creates a service
        status_code, body = p.request(
            "POST",
            f"{API}/auth/login",
            {"email": provider_email, "password": "Password@123"},
        )
        assert status_code == 200 and body["user"]["role"] == "Service Provider", body
        p.token = body["access_token"]

        status_code, profile_body = p.request("GET", f"{API}/providers/me/profile")
        assert status_code == 200, profile_body
        provider_id = profile_body["id"]

        status_code, svc_body = p.request(
            "POST",
            f"{API}/providers/services",
            {
                "title": "Grand Wedding Lawn",
                "category": "Venue",
                "description": "Outdoor lawn for up to 600 guests.",
                "price": 150000,
            },
        )
        assert status_code == 201, svc_body
        service_id = svc_body["id"]
        print("3. Provider application / admin approval / service CRUD OK")

        # Customer creates event, saves vendor, creates booking
        status_code, ev_body = c.request(
            "POST",
            f"{API}/events",
            {
                "title": "Aarav & Meera Wedding",
                "eventType": "Wedding",
                "eventDate": (date.today() + timedelta(days=30)).isoformat(),
                "location": "Jaipur",
                "guestCount": 350,
                "budget": 500000,
            },
        )
        assert status_code == 201, ev_body
        event_id = ev_body["id"]

        status_code, _ = c.request("POST", f"{API}/providers/{provider_id}/save")
        assert status_code == 200

        status_code, bk_body = c.request(
            "POST",
            f"{API}/bookings",
            {
                "providerId": provider_id,
                "eventId": event_id,
                "serviceId": service_id,
                "bookingDate": (date.today() + timedelta(days=30)).isoformat(),
                "notes": "Please include lighting.",
            },
        )
        assert status_code == 201 and bk_body["amount"] == 150000.0, bk_body
        booking_id = bk_body["id"]

        # Provider confirms then completes booking
        status_code, bk_body = p.request(
            "PATCH",
            f"{API}/bookings/{booking_id}/status",
            {"status": "confirmed"},
        )
        assert status_code == 200 and bk_body["status"] == "confirmed", bk_body
        status_code, bk_body = p.request(
            "PATCH",
            f"{API}/bookings/{booking_id}/status",
            {"status": "completed"},
        )
        assert status_code == 200 and bk_body["status"] == "completed", bk_body

        # Customer reviews provider
        status_code, rv_body = c.request(
            "POST",
            f"{API}/providers/{provider_id}/reviews",
            {"bookingId": booking_id, "rating": 5, "comment": "Amazing venue!"},
        )
        assert status_code == 201 and rv_body["rating"] == 5, rv_body

        # Issue report + admin resolution
        status_code, is_body = c.request(
            "POST",
            f"{API}/issues",
            {
                "subject": "Sample inquiry issue",
                "description": "Testing issue reporting workflow end to end.",
            },
        )
        assert status_code == 201, is_body
        status_code, is_body = a.request(
            "PATCH",
            f"{API}/issues/{is_body['id']}",
            {"status": "resolved", "resolutionNotes": "Resolved in test."},
        )
        assert status_code == 200 and is_body["status"] == "resolved", is_body
        print("4. Events / saved vendors / bookings / reviews / issues OK")

        # Dashboard overview for End User, Service Provider, Super Admin
        for label, client in [
            ("End User", c),
            ("Service Provider", p),
            ("Super Admin", a),
        ]:
            status_code, ov = client.request("GET", f"{API}/dashboard/overview")
            assert status_code == 200, f"{label} dashboard failed: {ov}"
            assert ov["role"] == label, ov
            assert len(ov["stats"]) == 4, ov
            assert len(ov["charts"]["monthly_bookings"]) == 6, ov
            assert len(ov["charts"]["booking_status"]) == 4, ov
            assert len(ov["recent_activity"]) >= 1, ov

        # Notifications + read-all
        status_code, notif = c.request("GET", f"{API}/notifications")
        assert status_code == 200 and notif["total"] >= 1, notif
        status_code, _ = c.request("PATCH", f"{API}/notifications/read-all")
        assert status_code == 200

        # Dashboard search
        status_code, srch = a.request("GET", f"{API}/dashboard/search?q={tag}")
        assert status_code == 200 and len(srch["results"]) >= 1, srch
        print("5. Role-aware dashboards / charts / activity / notifications / search OK")

        # Forgot + Reset password flow (verify single-use token & session revocation)
        status_code, _ = c.request(
            "POST",
            f"{API}/auth/forgot-password",
            {"email": customer_email},
        )
        assert status_code == 200

        # Inject a known token hash for verification since dev email logs to stdout
        raw_reset = generate_opaque_token(32)
        db = SessionLocal()
        try:
            cust_user = db.scalar(select(User).where(User.email == customer_email))
            from datetime import datetime, timezone
            db.add(
                PasswordResetToken(
                    user_id=cust_user.id,
                    token_hash=hash_token(raw_reset),
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
                )
            )
            db.commit()
        finally:
            db.close()

        status_code, _ = c.request(
            "POST",
            f"{API}/auth/reset-password",
            {
                "token": raw_reset,
                "password": "NewPassword@456",
                "confirmPassword": "NewPassword@456",
            },
        )
        assert status_code == 200

        # Reuse token must fail
        status_code, _ = c.request(
            "POST",
            f"{API}/auth/reset-password",
            {
                "token": raw_reset,
                "password": "AnotherPassword@789",
                "confirmPassword": "AnotherPassword@789",
            },
        )
        assert status_code == 400

        # Old refresh cookie must now be revoked
        status_code, _ = c.request("POST", f"{API}/auth/refresh")
        assert status_code == 401

        # New password works + logout
        status_code, body = c.request(
            "POST",
            f"{API}/auth/login",
            {"email": customer_email, "password": "NewPassword@456"},
        )
        assert status_code == 200 and body["access_token"], body
        status_code, _ = c.request("POST", f"{API}/auth/logout")
        assert status_code == 200
        status_code, _ = c.request("POST", f"{API}/auth/refresh")
        assert status_code == 401
        print("6. Forgot password / reset password / session revocation / logout OK")

        print("\nALL END-TO-END TESTS PASSED!")

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        cleanup(tag, created_users, created_apps)
        print("Test data cleaned up.")


if __name__ == "__main__":
    main()
