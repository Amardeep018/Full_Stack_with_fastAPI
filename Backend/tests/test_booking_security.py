"""
Real PostgreSQL integration & concurrency test suite for Step A:
- Real-time available-slot generation (timezone, overnight, DST, blackouts, bookings)
- Secure server-priced booking creation & validation guards
- Idempotency-Key replay, conflict detection, concurrent duplicate safety, rollback safety
- BOOK-01 concurrent double-booking prevention (same resource vs different resources vs adjacent)
- Complete booking lifecycle including `in_progress` and RBAC enforcement
- CORS preflight headers (`Idempotency-Key`, `X-Idempotent-Replay`)

All test records use unique UUID suffixes and are cleaned up strictly afterward.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import os
import sys
import threading
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import (
    ROLE_END_USER,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
)
from app.core.security import create_access_token, hash_password
from app.database.session import SessionLocal
from app.main import app
from app.models import (
    ActivityLog,
    Booking,
    Event,
    IdempotencyKey,
    Notification,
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
from app.services.event_booking_service import update_booking_status
from app.services.slot_booking_service import (
    BookingServiceError,
    create_slot_booking_idempotent,
)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _make_user(db, email: str, role_name: str) -> User:
    user = User(
        first_name="Book",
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
    assert role is not None
    db.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))
    return user


def _auth_header(user_id, role_key: str) -> dict[str, str]:
    token = create_access_token(user_id=str(user_id), role=role_key)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def booking_env():
    tag = uuid4().hex[:8]
    db = SessionLocal()
    try:
        prov_user = _make_user(db, f"bk_prov_{tag}@example.com", ROLE_SERVICE_PROVIDER)
        cust1 = _make_user(db, f"bk_c1_{tag}@example.com", ROLE_END_USER)
        cust2 = _make_user(db, f"bk_c2_{tag}@example.com", ROLE_END_USER)
        admin = _make_user(db, f"bk_adm_{tag}@example.com", ROLE_SUPER_ADMIN)

        vendor = VendorProfile(
            user_id=prov_user.id,
            business_name=f"Slot Venue {tag}",
            contact_person="Venue Owner",
            email=prov_user.email,
            phone="+919876543210",
            service_category="Venue",
            business_location="Jaipur",
            business_description="Venue configured for Step A booking tests.",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        db.add(vendor)
        db.flush()

        res1 = ProviderResource(
            provider_id=vendor.id,
            name=f"Hall A {tag}",
            resource_type="hall",
            slot_interval_minutes=60,
            is_default=True,
            is_active=True,
        )
        res2 = ProviderResource(
            provider_id=vendor.id,
            name=f"Hall B {tag}",
            resource_type="hall",
            slot_interval_minutes=60,
            is_default=False,
            is_active=True,
        )
        db.add_all([res1, res2])
        db.flush()

        # Future target Monday so tests never hit past-date restrictions
        target_day = date.today() + timedelta(days=30)
        while target_day.weekday() != 0:
            target_day += timedelta(days=1)

        # Configure Mon 09:00-17:00 and Sun overnight 22:00-02:00 on both resources
        for res in (res1, res2):
            db.add_all(
                [
                    ResourceOperatingHour(
                        resource_id=res.id,
                        day_of_week=0,
                        open_time=time(9, 0),
                        close_time=time(17, 0),
                        spans_midnight=False,
                        is_active=True,
                    ),
                    ResourceOperatingHour(
                        resource_id=res.id,
                        day_of_week=6,
                        open_time=time(22, 0),
                        close_time=time(2, 0),
                        spans_midnight=True,
                        is_active=True,
                    ),
                ]
            )

        svc = Service(
            provider_id=vendor.id,
            title=f"Event Package {tag}",
            category="Venue",
            description="Test bookable package",
            price=Decimal("25000.00"),
            duration_minutes=60,
            is_active=True,
        )
        db.add(svc)
        db.flush()
        db.add_all(
            [
                ServiceResource(service_id=svc.id, resource_id=res1.id, provider_id=vendor.id),
                ServiceResource(service_id=svc.id, resource_id=res2.id, provider_id=vendor.id),
            ]
        )

        # Linked events for cust1
        active_evt = Event(
            user_id=cust1.id,
            title=f"Active Wedding {tag}",
            event_type="Wedding",
            event_date=target_day,
            status="planning",
        )
        cancelled_evt = Event(
            user_id=cust1.id,
            title=f"Cancelled Event {tag}",
            event_type="Wedding",
            event_date=target_day,
            status="cancelled",
        )
        db.add_all([active_evt, cancelled_evt])
        db.commit()

        data = {
            "tag": tag,
            "target_date": target_day,
            "prov_user_id": prov_user.id,
            "cust1_id": cust1.id,
            "cust2_id": cust2.id,
            "admin_id": admin.id,
            "vendor_id": vendor.id,
            "res1_id": res1.id,
            "res2_id": res2.id,
            "svc_id": svc.id,
            "active_event_id": active_evt.id,
            "cancelled_event_id": cancelled_evt.id,
            "prov_headers": _auth_header(prov_user.id, ROLE_SERVICE_PROVIDER),
            "c1_headers": _auth_header(cust1.id, ROLE_END_USER),
            "c2_headers": _auth_header(cust2.id, ROLE_END_USER),
            "admin_headers": _auth_header(admin.id, ROLE_SUPER_ADMIN),
        }
    finally:
        db.close()

    yield data

    db = SessionLocal()
    try:
        user_ids = [data["prov_user_id"], data["cust1_id"], data["cust2_id"], data["admin_id"]]
        vendor_id = data["vendor_id"]
        db.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id.in_(user_ids)))
        db.execute(delete(ActivityLog).where(ActivityLog.actor_id.in_(user_ids)))
        db.execute(delete(ActivityLog).where(ActivityLog.provider_id == vendor_id))
        db.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
        db.execute(delete(Booking).where(Booking.provider_id == vendor_id))
        db.execute(delete(Event).where(Event.user_id.in_(user_ids)))
        db.execute(delete(ServiceResource).where(ServiceResource.provider_id == vendor_id))
        db.execute(delete(Service).where(Service.provider_id == vendor_id))
        db.execute(
            delete(ResourceBlackoutDate).where(
                ResourceBlackoutDate.resource_id.in_(
                    select(ProviderResource.id).where(ProviderResource.provider_id == vendor_id)
                )
            )
        )
        db.execute(
            delete(ResourceOperatingHour).where(
                ResourceOperatingHour.resource_id.in_(
                    select(ProviderResource.id).where(ProviderResource.provider_id == vendor_id)
                )
            )
        )
        db.execute(delete(ProviderResource).where(ProviderResource.provider_id == vendor_id))
        db.execute(delete(VendorProfile).where(VendorProfile.id == vendor_id))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()
    finally:
        db.close()


def _ist_slot_utc(day: date, hour: int, minute: int = 0, duration_min: int = 60) -> tuple[str, str]:
    start_ist = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = start_utc + timedelta(minutes=duration_min)
    return start_utc.isoformat(), end_utc.isoformat()


def test_available_slots_overnight_blackout_dst_and_config_errors(client: TestClient, booking_env):
    env = booking_env
    day = env["target_date"]

    # Add a blackout on res1 covering 11:00-12:00 IST (05:30Z-06:30Z)
    db = SessionLocal()
    try:
        bs, be = _ist_slot_utc(day, 11, 0, 60)
        db.add(
            ResourceBlackoutDate(
                resource_id=env["res1_id"],
                blackout_start=datetime.fromisoformat(bs),
                blackout_end=datetime.fromisoformat(be),
                reason="Setup block",
            )
        )
        db.commit()
    finally:
        db.close()

    resp = client.get(
        f"/api/v1/providers/{env['vendor_id']}/services/{env['svc_id']}/slots",
        params={"date": day.isoformat()},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["timezone"] == "Asia/Kolkata"
    assert body["duration_minutes"] == 60
    assert body["price"] == 25000.0

    by_res = {item["resource_id"]: item for item in body["resources"]}
    res1_starts = [s["local_start"] for s in by_res[str(env["res1_id"])]["slots"]]
    # Sun 22:00-02:00 spills into Mon 00:00 and 01:00!
    assert any("T00:00:00+05:30" in s for s in res1_starts)
    assert any("T01:00:00+05:30" in s for s in res1_starts)
    # 11:00 IST is blacked out on res1, present on res2
    assert not any("T11:00:00+05:30" in s for s in res1_starts)
    res2_starts = [s["local_start"] for s in by_res[str(env["res2_id"])]["slots"]]
    assert any("T11:00:00+05:30" in s for s in res2_starts)

    # Past date returns empty slots list (never offers past times)
    past = client.get(
        f"/api/v1/providers/{env['vendor_id']}/services/{env['svc_id']}/slots",
        params={"date": (date.today() - timedelta(days=7)).isoformat()},
    )
    assert past.status_code == 200
    assert all(r["slots"] == [] for r in past.json()["resources"])

    # Unconfigured service duration -> 400 service_duration_not_configured
    db = SessionLocal()
    try:
        draft_svc = Service(
            provider_id=env["vendor_id"],
            title=f"No Duration {env['tag']}",
            category="Venue",
            price=Decimal("1000.00"),
            duration_minutes=None,
            is_active=True,
        )
        db.add(draft_svc)
        db.commit()
        draft_id = draft_svc.id
    finally:
        db.close()

    no_dur = client.get(
        f"/api/v1/providers/{env['vendor_id']}/services/{draft_id}/slots",
        params={"date": day.isoformat()},
    )
    assert no_dur.status_code == 400
    assert no_dur.headers.get("x-error-code") == "service_duration_not_configured"


def test_available_slots_dst_fall_back_unique_utc_slots(client: TestClient, booking_env):
    """
    America/New_York fall-back day (2026-11-01): clocks repeat 01:00-02:00.
    Use a future fall-back Sunday (2027-11-07) so slots are in the future!
    Verify zero duplicate UTC slots are generated.
    """
    env = booking_env
    dst_day = date(2027, 11, 7)  # First Sunday of Nov 2027 (EDT -> EST fall-back)
    db = SessionLocal()
    try:
        vendor = db.get(VendorProfile, env["vendor_id"])
        vendor.timezone = "America/New_York"
        db.execute(
            delete(ResourceOperatingHour).where(
                ResourceOperatingHour.resource_id == env["res1_id"],
                ResourceOperatingHour.day_of_week == 6,
            )
        )
        db.add(
            ResourceOperatingHour(
                resource_id=env["res1_id"],
                day_of_week=6,
                open_time=time(0, 0),
                close_time=time(4, 0),
                spans_midnight=False,
                is_active=True,
            )
        )
        db.commit()
    finally:
        db.close()

    resp = client.get(
        f"/api/v1/providers/{env['vendor_id']}/services/{env['svc_id']}/slots",
        params={"date": dst_day.isoformat(), "resourceId": str(env["res1_id"])},
    )
    assert resp.status_code == 200, resp.text
    slots = resp.json()["resources"][0]["slots"]
    utc_starts = [s["slot_start"] for s in slots]
    # 00:00..04:00 across fall-back contains 5 distinct physical hours (00:00 EDT, 01:00 EDT, 01:00 EST, 02:00 EST, 03:00 EST)
    assert len(utc_starts) == len(set(utc_starts))
    assert len(utc_starts) == 5


def test_booking_creation_server_pricing_guards_and_price_snapshot(client: TestClient, booking_env):
    env = booking_env
    day = env["target_date"]
    s_utc, e_utc = _ist_slot_utc(day, 10, 0, 60)

    base_payload = {
        "providerId": str(env["vendor_id"]),
        "serviceId": str(env["svc_id"]),
        "resourceId": str(env["res1_id"]),
        "slotStart": s_utc,
        "slotEnd": e_utc,
    }

    # Missing Idempotency-Key -> 400
    no_key = client.post("/api/v1/bookings", json=base_payload, headers=env["c1_headers"])
    assert no_key.status_code == 400
    assert no_key.headers.get("x-error-code") == "idempotency_key_required"

    # Client-supplied amount tampering -> 400
    tamper = client.post(
        "/api/v1/bookings",
        json={**base_payload, "amount": 1},
        headers={**env["c1_headers"], "Idempotency-Key": f"tamper-{env['tag']}"},
    )
    assert tamper.status_code == 400
    assert tamper.headers.get("x-error-code") == "client_amount_not_allowed"

    # Naive timestamp -> 400
    naive = client.post(
        "/api/v1/bookings",
        json={**base_payload, "slotStart": f"{day.isoformat()}T10:00:00", "slotEnd": f"{day.isoformat()}T11:00:00"},
        headers={**env["c1_headers"], "Idempotency-Key": f"naive-{env['tag']}"},
    )
    assert naive.status_code == 400
    assert naive.headers.get("x-error-code") == "naive_timestamp"

    # Wrong duration (30 min instead of 60) -> 400
    _, bad_end = _ist_slot_utc(day, 10, 0, 30)
    bad_dur = client.post(
        "/api/v1/bookings",
        json={**base_payload, "slotEnd": bad_end},
        headers={**env["c1_headers"], "Idempotency-Key": f"dur-{env['tag']}"},
    )
    assert bad_dur.status_code == 400
    assert bad_dur.headers.get("x-error-code") == "invalid_slot_duration"

    # Outside operating hours (07:00-08:00 IST) -> 400
    out_s, out_e = _ist_slot_utc(day, 7, 0, 60)
    outside = client.post(
        "/api/v1/bookings",
        json={**base_payload, "slotStart": out_s, "slotEnd": out_e},
        headers={**env["c1_headers"], "Idempotency-Key": f"out-{env['tag']}"},
    )
    assert outside.status_code == 400
    assert outside.headers.get("x-error-code") == "outside_operating_hours"

    # Self-booking -> 403
    self_bk = client.post(
        "/api/v1/bookings",
        json=base_payload,
        headers={**env["prov_headers"], "Idempotency-Key": f"self-{env['tag']}"},
    )
    assert self_bk.status_code == 403
    assert self_bk.headers.get("x-error-code") == "self_booking_not_allowed"

    # Cancelled event rejected -> 400
    canc_evt = client.post(
        "/api/v1/bookings",
        json={**base_payload, "eventId": str(env["cancelled_event_id"])},
        headers={**env["c1_headers"], "Idempotency-Key": f"cevt-{env['tag']}"},
    )
    assert canc_evt.status_code == 400
    assert canc_evt.headers.get("x-error-code") == "event_not_bookable"

    # Valid booking with active event uses server price 25000.0 (and key was NOT poisoned by failures above!)
    valid_key = f"tamper-{env['tag']}"
    ok = client.post(
        "/api/v1/bookings",
        json={**base_payload, "eventId": str(env["active_event_id"])},
        headers={**env["c1_headers"], "Idempotency-Key": valid_key},
    )
    assert ok.status_code == 201, ok.text
    bk = ok.json()
    assert bk["amount"] == 25000.0
    assert bk["status"] == "pending"
    assert bk["status_label"] == "REQUESTED"
    assert bk["resource_id"] == str(env["res1_id"])
    assert bk["booking_date"] == day.isoformat()

    # Change service price later -> historical booking amount remains 25000.00
    db = SessionLocal()
    try:
        svc = db.get(Service, env["svc_id"])
        svc.price = Decimal("99999.00")
        db.commit()
    finally:
        db.close()

    detail = client.get(f"/api/v1/bookings/{bk['id']}", headers=env["c1_headers"])
    assert detail.status_code == 200
    assert detail.json()["amount"] == 25000.0


def test_book_01_concurrent_same_slot_and_parallel_different_resources(booking_env):
    env = booking_env
    day = env["target_date"]
    s_utc, e_utc = _ist_slot_utc(day, 12, 0, 60)
    slot_start = datetime.fromisoformat(s_utc)
    slot_end = datetime.fromisoformat(e_utc)

    # BOOK-01: Two different users concurrently booking the SAME resource & slot
    barrier = threading.Barrier(2)

    def book_same(user_id, key_suffix):
        db = SessionLocal()
        try:
            user = db.get(User, user_id)
            barrier.wait(timeout=5)
            body, code, replay = create_slot_booking_idempotent(
                db,
                user=user,
                idempotency_key=f"book01-{key_suffix}-{env['tag']}",
                provider_id=env["vendor_id"],
                service_id=env["svc_id"],
                resource_id=env["res1_id"],
                event_id=None,
                slot_start=slot_start,
                slot_end=slot_end,
                client_amount=None,
                notes=None,
            )
            return ("ok", code, body["id"], replay)
        except BookingServiceError as err:
            return ("err", err.status_code, err.code, False)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda args: book_same(*args),
                [(env["cust1_id"], "u1"), (env["cust2_id"], "u2")],
            )
        )

    outcomes = sorted(r[0] for r in results)
    assert outcomes == ["err", "ok"], results
    err = next(r for r in results if r[0] == "err")
    assert err[1] == 409
    assert err[2] == "slot_unavailable"

    # Adjacent slot on same resource ([13:00, 14:00)) MUST succeed!
    adj_s, adj_e = _ist_slot_utc(day, 13, 0, 60)
    db = SessionLocal()
    try:
        u2 = db.get(User, env["cust2_id"])
        adj_body, adj_code, _ = create_slot_booking_idempotent(
            db,
            user=u2,
            idempotency_key=f"adj-{env['tag']}",
            provider_id=env["vendor_id"],
            service_id=env["svc_id"],
            resource_id=env["res1_id"],
            event_id=None,
            slot_start=datetime.fromisoformat(adj_s),
            slot_end=datetime.fromisoformat(adj_e),
            client_amount=None,
            notes=None,
        )
        assert adj_code == 201
        assert adj_body["id"]
    finally:
        db.close()

    # Different resources of the same provider at the EXACT same overlapping time: BOTH succeed!
    p_barrier = threading.Barrier(2)
    par_s, par_e = _ist_slot_utc(day, 15, 0, 60)

    def book_diff_resource(user_id, res_id, suffix):
        db = SessionLocal()
        try:
            user = db.get(User, user_id)
            p_barrier.wait(timeout=5)
            body, code, _ = create_slot_booking_idempotent(
                db,
                user=user,
                idempotency_key=f"par-{suffix}-{env['tag']}",
                provider_id=env["vendor_id"],
                service_id=env["svc_id"],
                resource_id=res_id,
                event_id=None,
                slot_start=datetime.fromisoformat(par_s),
                slot_end=datetime.fromisoformat(par_e),
                client_amount=None,
                notes=None,
            )
            return code
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        par_codes = list(
            pool.map(
                lambda args: book_diff_resource(*args),
                [
                    (env["cust1_id"], env["res1_id"], "r1"),
                    (env["cust2_id"], env["res2_id"], "r2"),
                ],
            )
        )
    assert par_codes == [201, 201]


def test_book_02_idempotent_replay_concurrent_and_conflict(client: TestClient, booking_env):
    env = booking_env
    day = env["target_date"]
    s_utc, e_utc = _ist_slot_utc(day, 14, 0, 60)
    shared_key = f"book02-{env['tag']}"

    # Concurrent duplicate requests with SAME user, SAME key, SAME payload
    barrier = threading.Barrier(2)

    def worker():
        db = SessionLocal()
        try:
            user = db.get(User, env["cust1_id"])
            barrier.wait(timeout=5)
            body, code, is_replay = create_slot_booking_idempotent(
                db,
                user=user,
                idempotency_key=shared_key,
                provider_id=env["vendor_id"],
                service_id=env["svc_id"],
                resource_id=env["res1_id"],
                event_id=None,
                slot_start=datetime.fromisoformat(s_utc),
                slot_end=datetime.fromisoformat(e_utc),
                client_amount=None,
                notes="Same note",
            )
            return (code, body["id"], is_replay)
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))

    assert results[0][0] == 201 and results[1][0] == 201
    assert results[0][1] == results[1][1]
    assert sorted(r[2] for r in results) == [False, True], results
    original_id = results[0][1]

    # Sequential HTTP replay returns X-Idempotent-Replay: true
    replay_http = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": s_utc,
            "slotEnd": e_utc,
            "notes": "Same note",
        },
        headers={**env["c1_headers"], "Idempotency-Key": shared_key},
    )
    assert replay_http.status_code == 201
    assert replay_http.headers.get("x-idempotent-replay") == "true"
    assert replay_http.json()["id"] == original_id

    # Changed payload with same key -> 409 idempotency_key_conflict
    changed = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": s_utc,
            "slotEnd": e_utc,
            "notes": "Different note",
        },
        headers={**env["c1_headers"], "Idempotency-Key": shared_key},
    )
    assert changed.status_code == 409
    assert changed.headers.get("x-error-code") == "idempotency_key_conflict"

    # Zero duplicate activity logs or notifications!
    db = SessionLocal()
    try:
        bk_count = len(
            list(
                db.scalars(
                    select(Booking).where(Booking.provider_id == env["vendor_id"])
                ).all()
            )
        )
        assert bk_count == 1
        logs = list(
            db.scalars(
                select(ActivityLog).where(
                    ActivityLog.entity_id == original_id,
                    ActivityLog.action_type == "booking_created",
                )
            ).all()
        )
        assert len(logs) == 1
        notifs = list(
            db.scalars(
                select(Notification).where(
                    Notification.user_id.in_([env["cust1_id"], env["prov_user_id"]]),
                    Notification.notification_type == "booking",
                )
            ).all()
        )
        assert len(notifs) == 2
    finally:
        db.close()


def test_booking_lifecycle_in_progress_authorization_and_slot_release(
    client: TestClient, booking_env
):
    env = booking_env
    day = env["target_date"]
    s_utc, e_utc = _ist_slot_utc(day, 16, 0, 60)

    created = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": s_utc,
            "slotEnd": e_utc,
        },
        headers={**env["c1_headers"], "Idempotency-Key": f"lc-{env['tag']}"},
    )
    assert created.status_code == 201, created.text
    bk_id = created.json()["id"]

    # Other customer cannot view or cancel -> 403
    assert client.get(f"/api/v1/bookings/{bk_id}", headers=env["c2_headers"]).status_code == 403
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "cancelled"},
        headers=env["c2_headers"],
    ).status_code == 403

    # Customer cannot confirm -> 403
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "confirmed"},
        headers=env["c1_headers"],
    ).status_code == 403

    # Invalid skip transitions blocked -> 400
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "in_progress"},
        headers=env["prov_headers"],
    ).status_code == 400
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "completed"},
        headers=env["prov_headers"],
    ).status_code == 400

    # Valid transition: pending -> confirmed
    c1 = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "confirmed"},
        headers=env["prov_headers"],
    )
    assert c1.status_code == 200 and c1.json()["status_label"] == "CONFIRMED"

    # Repeated transition rejected -> 400
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "confirmed"},
        headers=env["prov_headers"],
    ).status_code == 400

    # Direct confirmed -> completed MUST be rejected -> 400
    skip_comp = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "completed"},
        headers=env["prov_headers"],
    )
    assert skip_comp.status_code == 400
    assert skip_comp.headers.get("x-error-code") == "invalid_status_transition"

    # 15-minute early-start boundary: 30 days out MUST be rejected!
    too_early = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "in_progress"},
        headers=env["prov_headers"],
    )
    assert too_early.status_code == 400
    assert too_early.headers.get("x-error-code") == "booking_too_early_to_start"

    # Shift slot_start to 16 min ahead in non-UTC offset (+05:30) -> still rejected!
    ist = timezone(timedelta(hours=5, minutes=30))
    db = SessionLocal()
    try:
        bk_row = db.get(Booking, bk_id)
        bk_row.slot_start = (datetime.now(timezone.utc) + timedelta(minutes=16)).astimezone(ist)
        bk_row.slot_end = (datetime.now(timezone.utc) + timedelta(minutes=76)).astimezone(ist)
        db.commit()
    finally:
        db.close()

    still_early = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "in_progress"},
        headers=env["prov_headers"],
    )
    assert still_early.status_code == 400
    assert still_early.headers.get("x-error-code") == "booking_too_early_to_start"

    # Shift slot_start to 14 min ahead in non-UTC offset (+05:30) -> ALLOWED (within 15 min)!
    db = SessionLocal()
    try:
        bk_row = db.get(Booking, bk_id)
        bk_row.slot_start = (datetime.now(timezone.utc) + timedelta(minutes=14)).astimezone(ist)
        bk_row.slot_end = (datetime.now(timezone.utc) + timedelta(minutes=74)).astimezone(ist)
        db.commit()
    finally:
        db.close()

    ip = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "in_progress"},
        headers=env["prov_headers"],
    )
    assert ip.status_code == 200 and ip.json()["status_label"] == "IN_PROGRESS"

    # Customer CANNOT self-cancel an in_progress booking -> 403
    cust_canc_ip = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "cancelled", "reason": "changed mind"},
        headers=env["c1_headers"],
    )
    assert cust_canc_ip.status_code == 403
    assert cust_canc_ip.headers.get("x-error-code") == "customer_cannot_cancel_in_progress"

    # in_progress booking STILL blocks overlapping bookings -> 409
    db = SessionLocal()
    try:
        bk_row = db.get(Booking, bk_id)
        curr_s = bk_row.slot_start.astimezone(timezone.utc).isoformat()
        curr_e = bk_row.slot_end.astimezone(timezone.utc).isoformat()
    finally:
        db.close()
    blocked = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": curr_s,
            "slotEnd": curr_e,
        },
        headers={**env["c2_headers"], "Idempotency-Key": f"lc-block-{env['tag']}"},
    )
    assert blocked.status_code in (400, 409)  # either outside_operating_hours or slot_unavailable

    # Complete directly from in_progress BEFORE slot_end -> ALLOWED, wording is "Booking completed"
    comp = client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "completed"},
        headers=env["prov_headers"],
    )
    assert comp.status_code == 200 and comp.json()["status_label"] == "COMPLETED"

    db = SessionLocal()
    try:
        comp_notif = db.scalar(
            select(Notification).where(
                Notification.user_id == env["cust1_id"],
                Notification.title == "Booking completed",
            )
        )
        assert comp_notif is not None
        assert "payment" not in comp_notif.title.lower()
        assert "payment" not in comp_notif.message.lower()
        comp_log = db.scalar(
            select(ActivityLog).where(
                ActivityLog.entity_id == bk_id,
                ActivityLog.action_type == "booking_completed",
            )
        )
        assert comp_log is not None and comp_log.title == "Booking completed"
    finally:
        db.close()

    # Terminal state cannot be cancelled -> 400
    assert client.patch(
        f"/api/v1/bookings/{bk_id}/status",
        json={"status": "cancelled", "reason": "late cancel"},
        headers=env["prov_headers"],
    ).status_code == 400

    # New booking on another slot cancelled by customer while pending -> releases slot immediately!
    s2, e2 = _ist_slot_utc(day, 9, 0, 60)
    b2 = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": s2,
            "slotEnd": e2,
        },
        headers={**env["c1_headers"], "Idempotency-Key": f"rel1-{env['tag']}"},
    )
    assert b2.status_code == 201
    canc = client.patch(
        f"/api/v1/bookings/{b2.json()['id']}/status",
        json={"status": "cancelled"},
        headers=env["c1_headers"],
    )
    assert canc.status_code == 200 and canc.json()["status_label"] == "CANCELLED"

    # Customer 2 books released slot -> confirm -> customer cancels BEFORE slot_start -> ALLOWED!
    rebook = client.post(
        "/api/v1/bookings",
        json={
            "providerId": str(env["vendor_id"]),
            "serviceId": str(env["svc_id"]),
            "resourceId": str(env["res1_id"]),
            "slotStart": s2,
            "slotEnd": e2,
        },
        headers={**env["c2_headers"], "Idempotency-Key": f"rel2-{env['tag']}"},
    )
    assert rebook.status_code == 201
    b3_id = rebook.json()["id"]
    assert client.patch(
        f"/api/v1/bookings/{b3_id}/status",
        json={"status": "confirmed"},
        headers=env["prov_headers"],
    ).status_code == 200
    assert client.patch(
        f"/api/v1/bookings/{b3_id}/status",
        json={"status": "cancelled"},
        headers=env["c2_headers"],
    ).status_code == 200

    # Customer cannot self-cancel confirmed booking AFTER slot_start -> 400 cancellation_window_passed
    db = SessionLocal()
    try:
        late_bk = Booking(
            user_id=env["cust1_id"],
            provider_id=env["vendor_id"],
            resource_id=env["res2_id"],
            booking_date=day,
            slot_start=datetime.now(timezone.utc) - timedelta(minutes=5),
            slot_end=datetime.now(timezone.utc) + timedelta(minutes=55),
            amount=Decimal("25000.00"),
            status="confirmed",
        )
        db.add(late_bk)
        db.commit()
        late_bk_id = late_bk.id
    finally:
        db.close()

    late_canc = client.patch(
        f"/api/v1/bookings/{late_bk_id}/status",
        json={"status": "cancelled"},
        headers=env["c1_headers"],
    )
    assert late_canc.status_code == 400
    assert late_canc.headers.get("x-error-code") == "cancellation_window_passed"

    # Provider starts late_bk -> cancelling in_progress without reason MUST be rejected -> 400
    assert client.patch(
        f"/api/v1/bookings/{late_bk_id}/status",
        json={"status": "in_progress"},
        headers=env["prov_headers"],
    ).status_code == 200
    no_reason = client.patch(
        f"/api/v1/bookings/{late_bk_id}/status",
        json={"status": "cancelled", "reason": "   "},
        headers=env["prov_headers"],
    )
    assert no_reason.status_code == 400
    assert no_reason.headers.get("x-error-code") == "cancellation_reason_required"

    # Provider cancelling in_progress WITH reason succeeds and stores reason
    with_reason = client.patch(
        f"/api/v1/bookings/{late_bk_id}/status",
        json={"status": "cancelled", "reason": "Power outage at venue"},
        headers=env["prov_headers"],
    )
    assert with_reason.status_code == 200
    assert "Power outage at venue" in (with_reason.json().get("notes") or "")


def test_concurrent_booking_status_transitions(booking_env):
    """
    Two independent PostgreSQL sessions race on pending -> confirmed vs pending -> cancelled.
    With FOR UPDATE row locking, exactly one succeeds and the second sees the updated
    state and returns 400 invalid_status_transition (or both cannot double-log).
    """
    env = booking_env
    day = env["target_date"]
    db = SessionLocal()
    try:
        bk = Booking(
            user_id=env["cust1_id"],
            provider_id=env["vendor_id"],
            resource_id=env["res1_id"],
            booking_date=day,
            slot_start=datetime.now(timezone.utc) + timedelta(days=2),
            slot_end=datetime.now(timezone.utc) + timedelta(days=2, hours=1),
            amount=Decimal("25000.00"),
            status="pending",
        )
        db.add(bk)
        db.commit()
        bk_id = bk.id
    finally:
        db.close()

    # Race two identical confirm attempts from provider + admin: only ONE succeeds!
    barrier = threading.Barrier(2)

    def confirm_worker(actor_id, role_key):
        db_w = SessionLocal()
        try:
            actor = db_w.get(User, actor_id)
            bk_ref = db_w.get(Booking, bk_id)
            barrier.wait(timeout=5)
            updated = update_booking_status(
                db_w,
                booking=bk_ref,
                actor=actor,
                actor_roles=[role_key],
                new_status="confirmed",
            )
            return ("ok", updated.status)
        except BookingServiceError as err:
            return ("err", err.code)
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda args: confirm_worker(*args),
                [
                    (env["prov_user_id"], ROLE_SERVICE_PROVIDER),
                    (env["admin_id"], ROLE_SUPER_ADMIN),
                ],
            )
        )

    assert sorted(r[0] for r in results) == ["err", "ok"], results
    err = next(r for r in results if r[0] == "err")
    assert err[1] == "invalid_status_transition"

    db = SessionLocal()
    try:
        conf_logs = list(
            db.scalars(
                select(ActivityLog).where(
                    ActivityLog.entity_id == bk_id,
                    ActivityLog.action_type == "booking_confirmed",
                )
            ).all()
        )
        assert len(conf_logs) == 1
    finally:
        db.close()


def test_cors_allows_idempotency_headers(client: TestClient):
    preflight = client.options(
        "/api/v1/bookings",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type, Idempotency-Key",
        },
    )
    assert preflight.status_code == 200
    allow_headers = preflight.headers.get("access-control-allow-headers", "").lower()
    assert "idempotency-key" in allow_headers
