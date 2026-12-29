"""
Real PostgreSQL pytest suite for Step 2.4:
Provider Timezone, Resource CRUD, Operating Hours, Blackout Dates (DST/conflicts),
Service Duration & Resource Assignment, RBAC, and Ownership Enforcement.
All test rows are isolated with unique UUID suffixes and cleaned up afterward.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
import sys
import threading
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select, text

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import (
    ROLE_END_USER,
    ROLE_MODERATOR,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
)
from app.core.security import create_access_token, hash_password
from app.database.session import SessionLocal
from app.main import app
from app.models import (
    ActivityLog,
    Booking,
    Notification,
    ProviderApplication,
    ProviderResource,
    ResourceBlackoutDate,
    ResourceOperatingHour,
    Role,
    Service,
    ServiceResource,
    User,
    VendorProfile,
    user_roles,
)
from app.services.provider_service import (
    delete_service,
    review_provider_application,
    update_service,
)
from app.services.resource_service import (
    ResourceServiceError,
    create_provider_resource,
    create_resource_blackout,
    ensure_default_resource,
    replace_resource_availability,
)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _make_user(db, email: str, role_name: str) -> User:
    user = User(
        first_name="Test",
        last_name=role_name,
        email=email,
        password_hash=hash_password("TestPass@123"),
        is_active=True,
        is_verified=True,
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()
    role = db.scalar(select(Role).where(Role.name == role_name))
    assert role is not None, f"Role {role_name} must be seeded"
    db.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))
    return user


def _make_vendor(db, user: User, business_name: str, tz: str | None = None) -> VendorProfile:
    vendor = VendorProfile(
        user_id=user.id,
        business_name=business_name,
        contact_person="Owner Name",
        email=user.email,
        phone="+919876543210",
        service_category="Venue",
        business_location="Jaipur, Rajasthan",
        business_description="Test vendor venue for Step 2.4 automated verification.",
        timezone=tz,
        is_active=True,
    )
    db.add(vendor)
    db.flush()
    return vendor


def _auth_header(user_id, role_key: str) -> dict[str, str]:
    token = create_access_token(user_id=str(user_id), role=role_key)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def env():
    tag = uuid4().hex[:8]
    emails = {
        "p1": f"res_p1_{tag}@example.com",
        "p2": f"res_p2_{tag}@example.com",
        "cust": f"res_cust_{tag}@example.com",
        "mod": f"res_mod_{tag}@example.com",
        "admin": f"res_admin_{tag}@example.com",
    }

    db = SessionLocal()
    try:
        p1 = _make_user(db, emails["p1"], ROLE_SERVICE_PROVIDER)
        p2 = _make_user(db, emails["p2"], ROLE_SERVICE_PROVIDER)
        cust = _make_user(db, emails["cust"], ROLE_END_USER)
        mod = _make_user(db, emails["mod"], ROLE_MODERATOR)
        admin = _make_user(db, emails["admin"], ROLE_SUPER_ADMIN)

        v1 = _make_vendor(db, p1, f"Royal Hall {tag}", tz=None)
        v2 = _make_vendor(db, p2, f"Grand Lawn {tag}", tz="Asia/Kolkata")
        db.commit()

        data = {
            "tag": tag,
            "p1_id": p1.id,
            "p2_id": p2.id,
            "cust_id": cust.id,
            "mod_id": mod.id,
            "admin_id": admin.id,
            "v1_id": v1.id,
            "v2_id": v2.id,
            "p1_headers": _auth_header(p1.id, ROLE_SERVICE_PROVIDER),
            "p2_headers": _auth_header(p2.id, ROLE_SERVICE_PROVIDER),
            "cust_headers": _auth_header(cust.id, ROLE_END_USER),
            "mod_headers": _auth_header(mod.id, ROLE_MODERATOR),
            "admin_headers": _auth_header(admin.id, ROLE_SUPER_ADMIN),
        }
    finally:
        db.close()

    yield data

    db = SessionLocal()
    try:
        user_ids = [data["p1_id"], data["p2_id"], data["cust_id"], data["mod_id"], data["admin_id"]]
        vendor_ids = [data["v1_id"], data["v2_id"]]
        # Also catch any VendorProfile created via provider approval test
        extra_vids = list(
            db.scalars(
                select(VendorProfile.id).where(VendorProfile.user_id.in_(user_ids))
            ).all()
        )
        all_vids = list(set(vendor_ids + extra_vids))

        db.execute(delete(Booking).where(Booking.provider_id.in_(all_vids)))
        db.execute(delete(ActivityLog).where(ActivityLog.actor_id.in_(user_ids)))
        db.execute(delete(ActivityLog).where(ActivityLog.provider_id.in_(all_vids)))
        db.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
        db.execute(delete(ServiceResource).where(ServiceResource.provider_id.in_(all_vids)))
        db.execute(delete(Service).where(Service.provider_id.in_(all_vids)))
        db.execute(
            delete(ResourceBlackoutDate).where(
                ResourceBlackoutDate.resource_id.in_(
                    select(ProviderResource.id).where(
                        ProviderResource.provider_id.in_(all_vids)
                    )
                )
            )
        )
        db.execute(
            delete(ResourceOperatingHour).where(
                ResourceOperatingHour.resource_id.in_(
                    select(ProviderResource.id).where(
                        ProviderResource.provider_id.in_(all_vids)
                    )
                )
            )
        )
        db.execute(delete(ProviderResource).where(ProviderResource.provider_id.in_(all_vids)))
        db.execute(delete(VendorProfile).where(VendorProfile.id.in_(all_vids)))
        db.execute(delete(ProviderApplication).where(ProviderApplication.user_id.in_(user_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()
    finally:
        db.close()


# -----------------------------------------
# 1. Timezone Tests
# -----------------------------------------

def test_provider_timezone_validation_and_future_booking_protection(client: TestClient, env):
    p1h = env["p1_headers"]

    # Initially unset (never silently defaulted)
    profile = client.get("/api/v1/providers/me/profile", headers=p1h)
    assert profile.status_code == 200
    assert profile.json()["timezone"] is None

    # Invalid IANA identifier rejected
    bad = client.patch("/api/v1/providers/me/profile", json={"timezone": "IST"}, headers=p1h)
    assert bad.status_code == 400
    assert bad.headers.get("x-error-code") == "invalid_timezone"

    # Mass assignment of provider_id rejected
    mass = client.patch(
        "/api/v1/providers/me/profile",
        json={"timezone": "Asia/Kolkata", "provider_id": str(env["v2_id"])},
        headers=p1h,
    )
    assert mass.status_code == 422

    # Valid IANA timezone saved without overwriting other fields
    ok = client.patch(
        "/api/v1/providers/me/profile",
        json={"timezone": "America/New_York"},
        headers=p1h,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["timezone"] == "America/New_York"
    assert ok.json()["business_name"] == f"Royal Hall {env['tag']}"

    # Insert a future confirmed booking -> changing timezone must return 409
    db = SessionLocal()
    try:
        future_start = datetime.now(timezone.utc) + timedelta(days=10)
        future_end = future_start + timedelta(hours=2)
        db.add(
            Booking(
                user_id=env["cust_id"],
                provider_id=env["v1_id"],
                booking_date=future_start.date(),
                slot_start=future_start,
                slot_end=future_end,
                amount=Decimal("1000.00"),
                status="confirmed",
            )
        )
        db.commit()
    finally:
        db.close()

    blocked = client.patch(
        "/api/v1/providers/me/profile",
        json={"timezone": "Asia/Kolkata"},
        headers=p1h,
    )
    assert blocked.status_code == 409
    assert blocked.headers.get("x-error-code") == "timezone_change_blocked"


# -----------------------------------------
# 2. Resource CRUD, Reuse, Ownership & RBAC
# -----------------------------------------

def test_resource_crud_active_inactive_and_name_reuse(client: TestClient, env):
    p1h = env["p1_headers"]

    # Create resource with unset slotIntervalMinutes
    c1 = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Ballroom A", "resourceType": "hall", "description": "Main hall"},
        headers=p1h,
    )
    assert c1.status_code == 201, c1.text
    r1 = c1.json()
    assert r1["is_active"] is True
    assert r1["is_default"] is False
    assert r1["slot_interval_minutes"] is None

    # Duplicate active name (case-insensitive) -> 409
    dup = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "ballroom a", "resourceType": "hall"},
        headers=p1h,
    )
    assert dup.status_code == 409
    assert dup.headers.get("x-error-code") == "duplicate_resource_name"

    # Negative/zero slotIntervalMinutes -> 422
    bad_int = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Ballroom B", "resourceType": "hall", "slotIntervalMinutes": 0},
        headers=p1h,
    )
    assert bad_int.status_code == 422

    # Update + deactivate
    upd = client.patch(
        f"/api/v1/providers/me/resources/{r1['id']}",
        json={"slotIntervalMinutes": 30, "isActive": False},
        headers=p1h,
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["slot_interval_minutes"] == 30
    assert upd.json()["is_active"] is False

    # Inactive name can now be reused!
    reuse = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Ballroom A", "resourceType": "hall", "slotIntervalMinutes": 60},
        headers=p1h,
    )
    assert reuse.status_code == 201, reuse.text

    # Listing returns both active and inactive
    listed = client.get("/api/v1/providers/me/resources", headers=p1h)
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    # Reactivating the old resource while name is taken -> 409
    reactivate = client.patch(
        f"/api/v1/providers/me/resources/{r1['id']}",
        json={"isActive": True},
        headers=p1h,
    )
    assert reactivate.status_code == 409
    assert reactivate.headers.get("x-error-code") == "duplicate_resource_name"

    # No hard-delete endpoint exposed
    del_resp = client.delete(
        f"/api/v1/providers/me/resources/{r1['id']}",
        headers=p1h,
    )
    assert del_resp.status_code in (404, 405)


def test_cross_provider_isolation_and_rbac(client: TestClient, env):
    p1h = env["p1_headers"]
    p2h = env["p2_headers"]

    r1 = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Team One", "resourceType": "team"},
        headers=p1h,
    ).json()

    # Provider 2 cannot read/edit/configure Provider 1's resource
    assert client.get(f"/api/v1/providers/me/resources/{r1['id']}", headers=p2h).status_code == 404
    assert client.patch(f"/api/v1/providers/me/resources/{r1['id']}", json={"name": "Hacked"}, headers=p2h).status_code == 404
    assert client.get(f"/api/v1/providers/me/resources/{r1['id']}/availability", headers=p2h).status_code == 404
    assert client.put(f"/api/v1/providers/me/resources/{r1['id']}/availability", json={"hours": []}, headers=p2h).status_code == 404
    assert client.get(f"/api/v1/providers/me/resources/{r1['id']}/blackouts", headers=p2h).status_code == 404

    # Moderator and End User are denied (403)
    for denied in (env["cust_headers"], env["mod_headers"]):
        assert client.get("/api/v1/providers/me/resources", headers=denied).status_code == 403
        assert client.post("/api/v1/providers/me/resources", json={"name": "X", "resourceType": "room"}, headers=denied).status_code == 403
        assert client.patch("/api/v1/providers/me/profile", json={"timezone": "UTC"}, headers=denied).status_code == 403
        assert client.get("/api/v1/providers/me/services", headers=denied).status_code == 403


# -----------------------------------------
# 3. Weekly Operating Hours
# -----------------------------------------

def test_operating_hours_multiple_overnight_and_overlaps(client: TestClient, env):
    p1h = env["p1_headers"]
    res_id = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Stage Hall", "resourceType": "hall"},
        headers=p1h,
    ).json()["id"]

    # Initially empty (no invented defaults)
    initial = client.get(f"/api/v1/providers/me/resources/{res_id}/availability", headers=p1h)
    assert initial.status_code == 200
    assert initial.json()["hours"] == []
    assert initial.json()["slot_interval_minutes"] is None

    # Valid: multiple windows on Mon + adjacent overnight Fri->Sat + Sun->Mon
    valid = client.put(
        f"/api/v1/providers/me/resources/{res_id}/availability",
        json={
            "slotIntervalMinutes": 30,
            "hours": [
                {"dayOfWeek": 0, "openTime": "09:00", "closeTime": "12:00", "spansMidnight": False, "isActive": True},
                {"dayOfWeek": 0, "openTime": "14:00", "closeTime": "18:00", "spansMidnight": False, "isActive": True},
                {"dayOfWeek": 4, "openTime": "18:00", "closeTime": "02:00", "spansMidnight": True, "isActive": True},
                {"dayOfWeek": 5, "openTime": "02:00", "closeTime": "08:00", "spansMidnight": False, "isActive": True},
                {"dayOfWeek": 6, "openTime": "22:00", "closeTime": "02:00", "spansMidnight": True, "isActive": True},
            ],
        },
        headers=p1h,
    )
    assert valid.status_code == 200, valid.text
    assert len(valid.json()["hours"]) == 5
    assert valid.json()["slot_interval_minutes"] == 30

    # Sunday->Monday overnight spillover overlap rejected
    sun_mon = client.put(
        f"/api/v1/providers/me/resources/{res_id}/availability",
        json={
            "slotIntervalMinutes": 30,
            "hours": [
                {"dayOfWeek": 6, "openTime": "20:00", "closeTime": "02:00", "spansMidnight": True, "isActive": True},
                {"dayOfWeek": 0, "openTime": "01:00", "closeTime": "06:00", "spansMidnight": False, "isActive": True},
            ],
        },
        headers=p1h,
    )
    assert sun_mon.status_code == 400
    assert sun_mon.headers.get("x-error-code") == "overlapping_operating_hours"

    # Invalid range: close <= open without spansMidnight
    bad_range = client.put(
        f"/api/v1/providers/me/resources/{res_id}/availability",
        json={
            "hours": [
                {"dayOfWeek": 1, "openTime": "18:00", "closeTime": "02:00", "spansMidnight": False, "isActive": True},
            ]
        },
        headers=p1h,
    )
    assert bad_range.status_code == 400
    assert bad_range.headers.get("x-error-code") == "invalid_operating_hours"


# -----------------------------------------
# 4. Blackout Dates: Timezone, DST & Booking Conflict
# -----------------------------------------

def test_blackout_dst_calendar_and_booking_conflict(client: TestClient, env):
    p1h = env["p1_headers"]
    res_id = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Garden Lawn", "resourceType": "hall"},
        headers=p1h,
    ).json()["id"]

    # Blocked while provider timezone is unset
    no_tz = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={"blackoutStartLocal": "2027-01-10T10:00", "blackoutEndLocal": "2027-01-10T12:00"},
        headers=p1h,
    )
    assert no_tz.status_code == 400
    assert no_tz.headers.get("x-error-code") == "timezone_not_configured"

    # Set America/New_York
    assert client.patch("/api/v1/providers/me/profile", json={"timezone": "America/New_York"}, headers=p1h).status_code == 200

    # Invalid calendar date rejected
    inv_date = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={"blackoutStartLocal": "2026-02-31T10:00", "blackoutEndLocal": "2026-02-31T12:00"},
        headers=p1h,
    )
    assert inv_date.status_code == 400
    assert inv_date.headers.get("x-error-code") == "invalid_calendar_date"

    # Spring-forward nonexistent local time rejected
    spring_gap = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={"blackoutStartLocal": "2026-03-08T02:30", "blackoutEndLocal": "2026-03-08T04:00"},
        headers=p1h,
    )
    assert spring_gap.status_code == 400
    assert spring_gap.headers.get("x-error-code") == "nonexistent_local_time"

    # Fall-back ambiguous local time without fold rejected (409)
    ambig = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={"blackoutStartLocal": "2026-11-01T01:30", "blackoutEndLocal": "2026-11-01T03:00"},
        headers=p1h,
    )
    assert ambig.status_code == 409
    assert ambig.headers.get("x-error-code") == "ambiguous_local_time"

    # Raw UTC blackout timestamps are rejected (must use local strings for server DST validation)
    utc_rejected = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={
            "blackoutStart": "2027-05-10T15:00:00Z",
            "blackoutEnd": "2027-05-10T18:00:00Z",
        },
        headers=p1h,
    )
    assert utc_rejected.status_code == 422

    # Fall-back explicit fold=1 succeeds and stores exact EST UTC instant (06:30Z)
    ok_fold1 = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={
            "blackoutStartLocal": "2026-11-01T01:30",
            "startFold": 1,
            "blackoutEndLocal": "2026-11-01T03:00",
            "reason": "DST test",
        },
        headers=p1h,
    )
    assert ok_fold1.status_code == 201, ok_fold1.text
    ok_body = ok_fold1.json()
    assert ok_body["blackout_start"].startswith("2026-11-01T06:30:00")
    assert ok_body["blackout_start"].endswith("Z") or ok_body["blackout_start"].endswith("+00:00")
    assert ok_body["created_at"].endswith("Z") or ok_body["created_at"].endswith("+00:00")
    blackout_id = ok_body["id"]

    # Delete blackout works
    assert client.delete(f"/api/v1/providers/me/resources/{res_id}/blackouts/{blackout_id}", headers=p1h).status_code == 200

    # Insert confirmed booking (2027-05-10 14:00Z..16:00Z = 10:00..12:00 EDT in America/New_York)
    db = SessionLocal()
    try:
        b_start = datetime(2027, 5, 10, 14, 0, tzinfo=timezone.utc)
        b_end = datetime(2027, 5, 10, 16, 0, tzinfo=timezone.utc)
        bk = Booking(
            user_id=env["cust_id"],
            provider_id=env["v1_id"],
            resource_id=res_id,
            booking_date=date(2027, 5, 10),
            slot_start=b_start,
            slot_end=b_end,
            amount=Decimal("2500.00"),
            status="confirmed",
        )
        db.add(bk)
        db.commit()
        booking_id = bk.id
    finally:
        db.close()

    # Local 11:00..14:00 EDT == 15:00Z..18:00Z overlaps the 14:00Z..16:00Z booking
    conflict = client.post(
        f"/api/v1/providers/me/resources/{res_id}/blackouts",
        json={
            "blackoutStartLocal": "2027-05-10T11:00",
            "blackoutEndLocal": "2027-05-10T14:00",
        },
        headers=p1h,
    )
    assert conflict.status_code == 409
    assert conflict.headers.get("x-error-code") == "blackout_conflicts_with_booking"

    # Existing booking was NOT auto-cancelled
    db = SessionLocal()
    try:
        assert db.get(Booking, booking_id).status == "confirmed"
    finally:
        db.close()


# -----------------------------------------
# 5. Services, Duration, Assignments & Default Resource on Approval
# -----------------------------------------

def test_services_duration_assignment_and_draft_behavior(client: TestClient, env):
    p1h = env["p1_headers"]
    p2h = env["p2_headers"]

    r1 = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Photo Team A", "resourceType": "team", "slotIntervalMinutes": 60},
        headers=p1h,
    ).json()
    r2 = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Other Provider Hall", "resourceType": "hall", "slotIntervalMinutes": 60},
        headers=p2h,
    ).json()

    # Draft service (no duration, no resources) -> saved, is_bookable=False
    draft = client.post(
        "/api/v1/providers/services",
        json={"title": "Draft Package", "category": "Venue", "price": 15000},
        headers=p1h,
    )
    assert draft.status_code == 201, draft.text
    d = draft.json()
    assert d["duration_minutes"] is None
    assert d["resource_ids"] == []
    assert d["is_bookable"] is False

    # Cross-provider resource assignment rejected
    cross = client.post(
        "/api/v1/providers/services",
        json={
            "title": "Bad Cross",
            "category": "Venue",
            "price": 10000,
            "durationMinutes": 120,
            "resourceIds": [r2["id"]],
        },
        headers=p1h,
    )
    assert cross.status_code == 400
    assert cross.headers.get("x-error-code") == "invalid_resource_assignment"

    # Assign duration + valid active resource -> becomes bookable
    updated = client.patch(
        f"/api/v1/providers/services/{d['id']}",
        json={"durationMinutes": 180, "resourceIds": [r1["id"]]},
        headers=p1h,
    )
    assert updated.status_code == 200, updated.text
    u = updated.json()
    assert u["duration_minutes"] == 180
    assert u["resource_ids"] == [r1["id"]]
    assert u["is_bookable"] is True

    # Public listing returns active+bookable service WITHOUT internal resource_ids
    pub_before = client.get(f"/api/v1/providers/{env['v1_id']}/services")
    assert pub_before.status_code == 200
    assert len(pub_before.json()) == 1
    assert "resource_ids" not in pub_before.json()[0]
    assert pub_before.json()[0]["is_bookable"] is True

    # Deactivate resource -> service automatically becomes Not Bookable & hidden from public listing
    assert client.patch(f"/api/v1/providers/me/resources/{r1['id']}", json={"isActive": False}, headers=p1h).status_code == 200
    mine = client.get("/api/v1/providers/me/services", headers=p1h)
    assert mine.status_code == 200
    svc_row = next(item for item in mine.json() if item["id"] == d["id"])
    assert svc_row["is_bookable"] is False
    assert svc_row["resource_ids"] == [r1["id"]]
    assert client.get(f"/api/v1/providers/{env['v1_id']}/services").json() == []

    # Cannot newly assign an inactive resource to another service
    new_bad = client.post(
        "/api/v1/providers/services",
        json={"title": "Another", "category": "Venue", "price": 5000, "durationMinutes": 60, "resourceIds": [r1["id"]]},
        headers=p1h,
    )
    assert new_bad.status_code == 400
    assert new_bad.headers.get("x-error-code") == "inactive_resource_assignment"

    # Deactivate service -> GET /me/services returns it, public /providers/{id}/services hides it
    assert client.patch(f"/api/v1/providers/services/{d['id']}", json={"isActive": False}, headers=p1h).status_code == 200
    assert len(client.get("/api/v1/providers/me/services", headers=p1h).json()) == 1
    assert len(client.get(f"/api/v1/providers/{env['v1_id']}/services").json()) == 0

    # Delete service preserves historical booking provider_id & amount via ON DELETE SET NULL (service_id)
    db = SessionLocal()
    try:
        bk = Booking(
            user_id=env["cust_id"],
            provider_id=env["v1_id"],
            service_id=d["id"],
            booking_date=date(2027, 6, 15),
            amount=Decimal("15000.00"),
            status="completed",
        )
        db.add(bk)
        db.commit()
        bk_id = bk.id
    finally:
        db.close()

    assert client.delete(f"/api/v1/providers/services/{d['id']}", headers=p1h).status_code == 200
    db = SessionLocal()
    try:
        preserved = db.get(Booking, bk_id)
        assert preserved is not None
        assert preserved.service_id is None
        assert preserved.provider_id == env["v1_id"]
        assert preserved.amount == Decimal("15000.00")
        del_log = db.scalar(
            select(ActivityLog).where(
                ActivityLog.action_type == "service_deleted",
                ActivityLog.entity_id == d["id"],
            )
        )
        assert del_log is not None
    finally:
        db.close()


def test_default_resource_created_on_provider_approval(client: TestClient, env):
    # Create a verified pending application for customer -> approve as super_admin
    db = SessionLocal()
    try:
        app_row = ProviderApplication(
            user_id=env["cust_id"],
            business_name=f"Approved Studio {env['tag']}",
            contact_person="Cust Owner",
            email=f"res_cust_{env['tag']}@example.com",
            phone="+919876543211",
            service_category="Photography",
            business_location="Mumbai, Maharashtra",
            business_description="Wedding photography studio awaiting approval in test.",
            status="pending",
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(app_row)
        db.commit()
        app_id = app_row.id
    finally:
        db.close()

    res = client.patch(
        f"/api/v1/providers/applications/{app_id}/review",
        json={"decision": "approved"},
        headers=env["admin_headers"],
    )
    assert res.status_code == 200, res.text

    db = SessionLocal()
    try:
        vendor = db.scalar(select(VendorProfile).where(VendorProfile.application_id == app_id))
        assert vendor is not None
        resources = list(
            db.scalars(
                select(ProviderResource).where(ProviderResource.provider_id == vendor.id)
            ).all()
        )
        assert len(resources) == 1
        assert resources[0].is_default is True
        assert resources[0].is_active is True
        assert resources[0].slot_interval_minutes is None
    finally:
        db.close()


def test_default_resource_collision_and_service_layer_slot_interval(env):
    db = SessionLocal()
    try:
        vendor = db.get(VendorProfile, env["v1_id"])
        # Pre-create an active non-default resource matching vendor.business_name
        existing = ProviderResource(
            provider_id=vendor.id,
            name=vendor.business_name,
            resource_type="hall",
            is_default=False,
            is_active=True,
        )
        db.add(existing)
        db.commit()

        # ensure_default_resource must pick a non-conflicting name instead of crashing
        default_res = ensure_default_resource(db, vendor)
        db.commit()
        assert default_res.is_default is True
        assert default_res.id != existing.id
        assert default_res.name.lower() != existing.name.lower()

        # Service-layer positive slot interval validation (bypassing Pydantic)
        with pytest.raises(ResourceServiceError) as exc_info:
            create_provider_resource(
                db,
                user_id=env["p1_id"],
                name="Bad Interval Resource",
                resource_type="room",
                description=None,
                slot_interval_minutes=0,
            )
        assert exc_info.value.code == "invalid_slot_interval"

        with pytest.raises(ResourceServiceError) as exc_info2:
            replace_resource_availability(
                db,
                user_id=env["p1_id"],
                resource_id=default_res.id,
                slot_interval_provided=True,
                slot_interval_minutes=-15,
                raw_hours=[],
            )
        assert exc_info2.value.code == "invalid_slot_interval"
    finally:
        db.close()


# -----------------------------------------
# 6. Multi-Session PostgreSQL Concurrency Tests (Step 2.4.2)
# -----------------------------------------

def _wait_for_blocked_backend(expected_min_blocked: int, target_pid_list: list[int], timeout: float = 5.0) -> bool:
    """
    Poll pg_stat_activity deterministically until at least `expected_min_blocked`
    of the given PostgreSQL backend PIDs are actively waiting on a Lock.
    """
    deadline = time.monotonic() + timeout
    if not target_pid_list:
        return False
    while time.monotonic() < deadline:
        db = SessionLocal()
        try:
            blocked = db.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE pid = ANY(:pids) AND wait_event_type = 'Lock'"
                ),
                {"pids": target_pid_list},
            ).scalar()
            if (blocked or 0) >= expected_min_blocked:
                return True
        finally:
            db.close()
        time.sleep(0.02)
    return False


def test_concurrent_duplicate_active_resource_creation(env):
    barrier = threading.Barrier(2)
    target_name = f"Parallel Hall {env['tag']}"

    def worker():
        db = SessionLocal()
        try:
            barrier.wait(timeout=5)
            create_provider_resource(
                db,
                user_id=env["p1_id"],
                name=target_name,
                resource_type="hall",
                description="Concurrency test",
                slot_interval_minutes=30,
            )
            return ("created", None)
        except ResourceServiceError as err:
            return ("error", err.code)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))

    statuses = sorted(r[0] for r in results)
    assert statuses == ["created", "error"], results
    err_code = next(r[1] for r in results if r[0] == "error")
    assert err_code == "duplicate_resource_name"

    db = SessionLocal()
    try:
        rows = list(
            db.scalars(
                select(ProviderResource).where(
                    ProviderResource.provider_id == env["v1_id"],
                    ProviderResource.name == target_name,
                    ProviderResource.is_active.is_(True),
                )
            ).all()
        )
        assert len(rows) == 1
    finally:
        db.close()


def test_concurrent_service_update_inactive_resource_race(env):
    # Seed service linked to R1, then deactivate R1 so only explicit retention is allowed
    db = SessionLocal()
    try:
        res = ProviderResource(
            provider_id=env["v1_id"],
            name=f"Legacy Team {env['tag']}",
            resource_type="team",
            is_default=False,
            is_active=True,
        )
        db.add(res)
        db.flush()
        svc = Service(
            provider_id=env["v1_id"],
            title=f"Race Service {env['tag']}",
            category="Venue",
            price=Decimal("5000.00"),
            duration_minutes=60,
            is_active=True,
        )
        db.add(svc)
        db.flush()
        db.add(
            ServiceResource(
                service_id=svc.id,
                resource_id=res.id,
                provider_id=env["v1_id"],
            )
        )
        res.is_active = False
        db.commit()
        svc_id = svc.id
        res_id = res.id
    finally:
        db.close()

    # Coordinator holds services FOR UPDATE so Worker A (remove) runs first and
    # Worker B (resubmit inactive R1) blocks specifically on services FOR UPDATE
    # while ALREADY holding vendor_profiles + provider_resources FOR SHARE.
    b_started = threading.Event()
    b_pid_holder: list[int] = []
    coord = SessionLocal()
    try:
        coord.scalar(select(Service).where(Service.id == svc_id).with_for_update())

        def worker_resubmit_inactive():
            db_b = SessionLocal()
            try:
                pid = db_b.execute(text("SELECT pg_backend_pid()")).scalar()
                b_pid_holder.append(pid)
                b_started.set()
                svc_ref = db_b.get(Service, svc_id)
                update_service(
                    db_b,
                    service=svc_ref,
                    updates={"resource_ids": [res_id]},
                )
                return ("updated", None)
            except ResourceServiceError as err:
                return ("error", err.code)
            finally:
                db_b.close()

        def worker_remove_inactive():
            db_a = SessionLocal()
            try:
                svc_ref = db_a.get(Service, svc_id)
                update_service(
                    db_a,
                    service=svc_ref,
                    updates={"resource_ids": []},
                )
                return ("removed", None)
            finally:
                db_a.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_b = pool.submit(worker_resubmit_inactive)
            assert b_started.wait(timeout=5)
            # Wait deterministically until Worker B is blocked on services FOR UPDATE
            assert _wait_for_blocked_backend(1, b_pid_holder, timeout=5.0)

            # Now Worker A runs removal — to ensure A acquires before B, we let coord
            # delete the link and commit (simulating A committing removal right before B gets lock)
            coord.execute(
                delete(ServiceResource).where(
                    ServiceResource.service_id == svc_id,
                    ServiceResource.resource_id == res_id,
                )
            )
            coord.commit()

            # Worker B now acquires services FOR UPDATE, re-reads FRESH assignments,
            # sees R1 is no longer assigned, and MUST reject with inactive_resource_assignment!
            res_b = fut_b.result(timeout=5)
            assert res_b == ("error", "inactive_resource_assignment"), res_b

            # Also verify a real subsequent remove call runs cleanly with no deadlock
            res_a = pool.submit(worker_remove_inactive).result(timeout=5)
            assert res_a == ("removed", None)
    finally:
        coord.close()

    db = SessionLocal()
    try:
        remaining = list(
            db.scalars(
                select(ServiceResource).where(ServiceResource.service_id == svc_id)
            ).all()
        )
        assert remaining == []
    finally:
        db.close()


def test_concurrent_blackout_creation_same_resource(env):
    db = SessionLocal()
    try:
        vendor = db.get(VendorProfile, env["v1_id"])
        vendor.timezone = "Asia/Kolkata"
        res = ProviderResource(
            provider_id=vendor.id,
            name=f"Blackout Hall {env['tag']}",
            resource_type="hall",
            is_default=False,
            is_active=True,
        )
        db.add(res)
        db.commit()
        res_id = res.id
    finally:
        db.close()

    barrier = threading.Barrier(2)
    windows = [
        ("2027-08-10T09:00", "2027-08-10T11:00", "Block A"),
        ("2027-08-10T13:00", "2027-08-10T15:00", "Block B"),
    ]

    def worker(window):
        start_s, end_s, reason = window
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            row = create_resource_blackout(
                db_w,
                user_id=env["p1_id"],
                resource_id=res_id,
                blackout_start_local=start_s,
                blackout_end_local=end_s,
                reason=reason,
            )
            return str(row.id)
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        created_ids = list(pool.map(worker, windows))

    assert len(set(created_ids)) == 2
    db = SessionLocal()
    try:
        rows = list(
            db.scalars(
                select(ResourceBlackoutDate)
                .where(ResourceBlackoutDate.resource_id == res_id)
                .order_by(ResourceBlackoutDate.blackout_start.asc())
            ).all()
        )
        assert len(rows) == 2
        assert rows[0].blackout_start.astimezone(timezone.utc) == datetime(2027, 8, 10, 3, 30, tzinfo=timezone.utc)
        assert rows[1].blackout_start.astimezone(timezone.utc) == datetime(2027, 8, 10, 7, 30, tzinfo=timezone.utc)
    finally:
        db.close()


def test_concurrent_provider_application_approval(env):
    db = SessionLocal()
    try:
        app_row = ProviderApplication(
            user_id=env["cust_id"],
            business_name=f"Concurrent Studio {env['tag']}",
            contact_person="Cust Owner",
            email=f"res_cust_{env['tag']}@example.com",
            phone="+919876543211",
            service_category="Photography",
            business_location="Pune, Maharashtra",
            business_description="Studio testing concurrent approval serialization safely.",
            status="pending",
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(app_row)
        db.commit()
        app_id = app_row.id
    finally:
        db.close()

    barrier = threading.Barrier(2)

    def worker():
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            review_provider_application(
                db_w,
                application_id=app_id,
                reviewer_id=env["admin_id"],
                decision="approved",
            )
            return ("approved", None)
        except ValueError as err:
            return ("already_processed", str(err))
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))

    assert sorted(r[0] for r in results) == ["already_processed", "approved"], results

    db = SessionLocal()
    try:
        vendors = list(
            db.scalars(
                select(VendorProfile).where(VendorProfile.application_id == app_id)
            ).all()
        )
        assert len(vendors) == 1
        defaults = list(
            db.scalars(
                select(ProviderResource).where(
                    ProviderResource.provider_id == vendors[0].id,
                    ProviderResource.is_default.is_(True),
                )
            ).all()
        )
        assert len(defaults) == 1
    finally:
        db.close()


def test_concurrent_service_update_and_delete(env):
    db = SessionLocal()
    try:
        svc = Service(
            provider_id=env["v1_id"],
            title=f"Delete Race Service {env['tag']}",
            category="Venue",
            price=Decimal("12000.00"),
            duration_minutes=90,
            is_active=True,
        )
        db.add(svc)
        db.flush()
        bk = Booking(
            user_id=env["cust_id"],
            provider_id=env["v1_id"],
            service_id=svc.id,
            booking_date=date(2027, 9, 20),
            amount=Decimal("12000.00"),
            status="completed",
        )
        db.add(bk)
        db.commit()
        svc_id = svc.id
        bk_id = bk.id
    finally:
        db.close()

    # Hold services FOR UPDATE briefly in coordinator, let update worker block on lock,
    # then let delete win while verifying booking history stays intact.
    upd_started = threading.Event()
    upd_pids: list[int] = []
    coord = SessionLocal()
    try:
        coord.scalar(select(Service).where(Service.id == svc_id).with_for_update())

        def worker_update():
            db_u = SessionLocal()
            try:
                upd_pids.append(db_u.execute(text("SELECT pg_backend_pid()")).scalar())
                upd_started.set()
                svc_ref = db_u.get(Service, svc_id)
                update_service(
                    db_u,
                    service=svc_ref,
                    updates={"title": "Updated After Delete"},
                )
                return ("updated", None)
            except LookupError as err:
                return ("not_found", str(err))
            finally:
                db_u.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            fut_u = pool.submit(worker_update)
            assert upd_started.wait(timeout=5)
            assert _wait_for_blocked_backend(1, upd_pids, timeout=5.0)

            # Delete inside coordinator (holding services FOR UPDATE) and commit
            locked_svc = coord.get(Service, svc_id)
            coord.delete(locked_svc)
            coord.commit()

            upd_result = fut_u.result(timeout=5)
            assert upd_result[0] == "not_found", upd_result
    finally:
        coord.close()

    # Also confirm delete_service locks cleanly and returns LookupError on repeat delete
    db = SessionLocal()
    try:
        ghost = Service(
            id=svc_id,
            provider_id=env["v1_id"],
            title="Ghost",
            category="Venue",
            price=Decimal("0.00"),
            is_active=True,
        )
        with pytest.raises(LookupError):
            delete_service(db, service=ghost, actor_id=env["p1_id"])

        assert db.get(Service, svc_id) is None
        preserved = db.get(Booking, bk_id)
        assert preserved is not None
        assert preserved.service_id is None
        assert preserved.provider_id == env["v1_id"]
        assert preserved.amount == Decimal("12000.00")
    finally:
        db.close()


# -----------------------------------------
# 7. Step 2.5.1 Hardening Tests (M-1, L-1, L-5)
# -----------------------------------------

def _assert_utc_iso(value: str) -> None:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"Expected tz-aware timestamp, got {value}"
    assert parsed.utcoffset() == timedelta(0), f"Expected UTC offset, got {value}"


def test_public_services_hidden_for_inactive_provider_and_utc_timestamps(
    client: TestClient, env
):
    p1h = env["p1_headers"]

    # Nonexistent provider returns 404 (matches GET /providers/{id})
    assert client.get(f"/api/v1/providers/{uuid4()}/services").status_code == 404

    r1 = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "UTC Hall", "resourceType": "hall", "slotIntervalMinutes": 60},
        headers=p1h,
    )
    assert r1.status_code == 201, r1.text
    r1_id = r1.json()["id"]

    created = client.post(
        "/api/v1/providers/services",
        json={
            "title": "Public Bookable Package",
            "category": "Venue",
            "price": 9000,
            "durationMinutes": 120,
            "resourceIds": [r1_id],
        },
        headers=p1h,
    )
    assert created.status_code == 201, created.text
    svc = created.json()
    _assert_utc_iso(svc["created_at"])
    _assert_utc_iso(svc["updated_at"])

    # Draft service should remain hidden from public catalog
    draft = client.post(
        "/api/v1/providers/services",
        json={"title": "Draft Hidden", "category": "Venue", "price": 5000},
        headers=p1h,
    )
    assert draft.status_code == 201, draft.text

    # Provider /me/services returns both active/draft + UTC timestamps + resource_ids
    mine = client.get("/api/v1/providers/me/services", headers=p1h)
    assert mine.status_code == 200
    assert len(mine.json()) == 2
    for row in mine.json():
        _assert_utc_iso(row["created_at"])
        _assert_utc_iso(row["updated_at"])

    # Active provider public listing returns ONLY active+bookable service, no resource_ids, UTC timestamps
    pub_active = client.get(f"/api/v1/providers/{env['v1_id']}/services")
    assert pub_active.status_code == 200, pub_active.text
    pub_rows = pub_active.json()
    assert len(pub_rows) == 1
    assert pub_rows[0]["id"] == svc["id"]
    assert "resource_ids" not in pub_rows[0]
    assert pub_rows[0]["is_bookable"] is True
    assert pub_rows[0]["is_active"] is True
    _assert_utc_iso(pub_rows[0]["created_at"])
    _assert_utc_iso(pub_rows[0]["updated_at"])

    # PATCH response timestamps are also UTC
    patched = client.patch(
        f"/api/v1/providers/services/{svc['id']}",
        json={"description": "Updated package details"},
        headers=p1h,
    )
    assert patched.status_code == 200, patched.text
    _assert_utc_iso(patched.json()["created_at"])
    _assert_utc_iso(patched.json()["updated_at"])

    # Deactivate parent VendorProfile -> public detail & public services BOTH return 404
    db = SessionLocal()
    try:
        vendor = db.get(VendorProfile, env["v1_id"])
        vendor.is_active = False
        db.commit()
    finally:
        db.close()

    assert client.get(f"/api/v1/providers/{env['v1_id']}").status_code == 404
    pub_inactive = client.get(f"/api/v1/providers/{env['v1_id']}/services")
    assert pub_inactive.status_code == 404

    # Provider's own /me/services remains accessible and unchanged
    mine_after = client.get("/api/v1/providers/me/services", headers=p1h)
    assert mine_after.status_code == 200
    assert len(mine_after.json()) == 2


def test_owner_resource_read_and_super_admin_service_management(
    client: TestClient, env
):
    p1h = env["p1_headers"]
    p2h = env["p2_headers"]
    admin_h = env["admin_headers"]

    # Create resource for Provider 1 and Provider 2
    r1_resp = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Owner Studio", "resourceType": "room", "slotIntervalMinutes": 30},
        headers=p1h,
    )
    assert r1_resp.status_code == 201, r1_resp.text
    r1_id = r1_resp.json()["id"]

    r2_resp = client.post(
        "/api/v1/providers/me/resources",
        json={"name": "Other Provider Room", "resourceType": "room"},
        headers=p2h,
    )
    assert r2_resp.status_code == 201, r2_resp.text
    r2_id = r2_resp.json()["id"]

    # Resource owner can read their own resource (200)
    owner_get = client.get(f"/api/v1/providers/me/resources/{r1_id}", headers=p1h)
    assert owner_get.status_code == 200, owner_get.text
    assert owner_get.json()["id"] == r1_id
    assert owner_get.json()["name"] == "Owner Studio"
    assert owner_get.json()["slot_interval_minutes"] == 30

    # Cross-provider read remains denied (404)
    assert client.get(f"/api/v1/providers/me/resources/{r1_id}", headers=p2h).status_code == 404

    # Create service owned by Provider 1
    svc_resp = client.post(
        "/api/v1/providers/services",
        json={
            "title": "Provider One Service",
            "category": "Venue",
            "price": 8500,
            "durationMinutes": 60,
            "resourceIds": [r1_id],
        },
        headers=p1h,
    )
    assert svc_resp.status_code == 201, svc_resp.text
    svc_id = svc_resp.json()["id"]

    # Super Admin may PATCH another provider's service (documented RBAC policy)
    sa_patch = client.patch(
        f"/api/v1/providers/services/{svc_id}",
        json={"title": "Super Admin Moderated Title"},
        headers=admin_h,
    )
    assert sa_patch.status_code == 200, sa_patch.text
    assert sa_patch.json()["title"] == "Super Admin Moderated Title"
    assert sa_patch.json()["provider_id"] == str(env["v1_id"])
    _assert_utc_iso(sa_patch.json()["created_at"])
    _assert_utc_iso(sa_patch.json()["updated_at"])

    # Even Super Admin cannot assign Provider 2's resource to Provider 1's service
    sa_cross = client.patch(
        f"/api/v1/providers/services/{svc_id}",
        json={"resourceIds": [r2_id]},
        headers=admin_h,
    )
    assert sa_cross.status_code == 400
    assert sa_cross.headers.get("x-error-code") == "invalid_resource_assignment"

    # Link a booking to verify history preservation when Super Admin deletes the service
    db = SessionLocal()
    try:
        bk = Booking(
            user_id=env["cust_id"],
            provider_id=env["v1_id"],
            service_id=svc_id,
            booking_date=date(2027, 10, 12),
            amount=Decimal("8500.00"),
            status="completed",
        )
        db.add(bk)
        db.commit()
        bk_id = bk.id
    finally:
        db.close()

    sa_del = client.delete(f"/api/v1/providers/services/{svc_id}", headers=admin_h)
    assert sa_del.status_code == 200, sa_del.text

    db = SessionLocal()
    try:
        assert db.get(Service, svc_id) is None
        preserved = db.get(Booking, bk_id)
        assert preserved is not None
        assert preserved.service_id is None
        assert preserved.provider_id == env["v1_id"]
        assert preserved.amount == Decimal("8500.00")

        del_log = db.scalar(
            select(ActivityLog).where(
                ActivityLog.action_type == "service_deleted",
                ActivityLog.entity_id == svc_id,
            )
        )
        assert del_log is not None
        assert del_log.actor_id == env["admin_id"]
    finally:
        db.close()
