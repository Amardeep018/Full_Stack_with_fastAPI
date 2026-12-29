"""
Real PostgreSQL multi-session concurrency tests verifying:
1. Concurrent service updates with preloaded ORM identity-map instances
2. Concurrent service rename followed by delete (ActivityLog records fresh title)
3. Concurrent provider application approval with preloaded ORM instances
4. Concurrent wrong OTP attempts (zero lost updates, hits lockout cleanly)
5. Concurrent valid OTP consumption (exactly one succeeds)
6. Concurrent refresh token rotation (exactly one succeeds)
7. Refresh token reuse detection revokes token family
8. Concurrent password reset with the same token (single-use)
9. Concurrent admin role updates serialize cleanly without corrupting user_roles

All records are UUID-isolated and cleaned up strictly afterward.
Existing production users, sessions, and bookings are never touched.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
import sys
import threading
import time
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.constants import (
    OTP_PURPOSE_REGISTRATION_EMAIL,
    ROLE_END_USER,
    ROLE_MODERATOR,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
)
from app.core.security import generate_opaque_token, hash_otp_code, hash_password, hash_token, verify_password
from app.database.session import SessionLocal
from app.models import (
    ActivityLog,
    Notification,
    OtpChallenge,
    PasswordResetToken,
    ProviderApplication,
    ProviderResource,
    RefreshSession,
    Role,
    Service,
    User,
    VendorProfile,
    user_roles,
)
from app.services.admin_service import update_user_account
from app.services.auth_service import (
    create_refresh_session,
    reset_password_with_token,
    rotate_refresh_session,
)
from app.services.otp_service import OtpError, verify_otp_challenge
from app.services.provider_service import (
    delete_service,
    review_provider_application,
    update_service,
)


def _make_user(db, email: str, role_names: list[str]) -> User:
    user = User(
        first_name="Conc",
        last_name="Test",
        email=email,
        password_hash=hash_password("InitPass@123"),
        is_active=True,
        is_verified=True,
        is_suspended=False,
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()
    for rname in role_names:
        role = db.scalar(select(Role).where(Role.name == rname))
        assert role is not None
        db.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))
    return user


def _wait_for_blocked_pid(pids: list[int], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pids:
            db = SessionLocal()
            try:
                blocked = db.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE pid = ANY(:pids) AND wait_event_type = 'Lock'"
                    ),
                    {"pids": pids},
                ).scalar()
                if (blocked or 0) >= 1:
                    return True
            finally:
                db.close()
        time.sleep(0.02)
    return False


@pytest.fixture
def cenv():
    tag = uuid4().hex[:8]
    db = SessionLocal()
    try:
        admin = _make_user(db, f"conc_adm_{tag}@example.com", [ROLE_SUPER_ADMIN])
        prov_u = _make_user(db, f"conc_prv_{tag}@example.com", [ROLE_SERVICE_PROVIDER])
        target_u = _make_user(db, f"conc_tgt_{tag}@example.com", [ROLE_END_USER])
        vendor = VendorProfile(
            user_id=prov_u.id,
            business_name=f"Conc Venue {tag}",
            contact_person="Owner",
            email=prov_u.email,
            phone="+919876543210",
            service_category="Venue",
            business_location="Jaipur",
            business_description="Concurrency hardening isolated test venue.",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        db.add(vendor)
        db.commit()

        data = {
            "tag": tag,
            "admin_id": admin.id,
            "prov_u_id": prov_u.id,
            "target_u_id": target_u.id,
            "target_email": target_u.email,
            "vendor_id": vendor.id,
        }
    finally:
        db.close()

    yield data

    db = SessionLocal()
    try:
        user_ids = [data["admin_id"], data["prov_u_id"], data["target_u_id"]]
        vendor_id = data["vendor_id"]
        extra_vids = list(
            db.scalars(select(VendorProfile.id).where(VendorProfile.user_id.in_(user_ids))).all()
        )
        all_vids = list(set([vendor_id] + extra_vids))

        db.execute(delete(ActivityLog).where(ActivityLog.actor_id.in_(user_ids)))
        db.execute(delete(ActivityLog).where(ActivityLog.target_user_id.in_(user_ids)))
        db.execute(delete(ActivityLog).where(ActivityLog.provider_id.in_(all_vids)))
        db.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
        db.execute(delete(OtpChallenge).where(OtpChallenge.destination == data["target_email"]))
        db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id.in_(user_ids)))
        db.execute(delete(RefreshSession).where(RefreshSession.user_id.in_(user_ids)))
        db.execute(delete(Service).where(Service.provider_id.in_(all_vids)))
        db.execute(delete(ProviderResource).where(ProviderResource.provider_id.in_(all_vids)))
        db.execute(delete(VendorProfile).where(VendorProfile.id.in_(all_vids)))
        db.execute(delete(ProviderApplication).where(ProviderApplication.user_id.in_(user_ids)))
        db.execute(delete(User).where(User.id.in_(user_ids)))
        db.commit()
    finally:
        db.close()


def test_concurrent_service_updates_with_preloaded_identity_map(cenv):
    db = SessionLocal()
    try:
        svc = Service(
            provider_id=cenv["vendor_id"],
            title=f"Old Title {cenv['tag']}",
            category="Venue",
            price=Decimal("10000.00"),
            duration_minutes=60,
            is_active=True,
        )
        db.add(svc)
        db.commit()
        svc_id = svc.id
    finally:
        db.close()

    # Session B preloads stale Service into identity map BEFORE Session A renames and holds lock
    db_a = SessionLocal()
    db_b = SessionLocal()
    started = threading.Event()
    b_pids: list[int] = []
    try:
        svc_a = db_a.scalar(select(Service).where(Service.id == svc_id).with_for_update())
        svc_b_preloaded = db_b.get(Service, svc_id)
        assert svc_b_preloaded.title == f"Old Title {cenv['tag']}"

        def worker_b():
            try:
                b_pids.append(db_b.execute(text("SELECT pg_backend_pid()")).scalar())
                started.set()
                updated = update_service(
                    db_b,
                    service=svc_b_preloaded,
                    updates={"price": Decimal("18000.00")},
                )
                return updated.title, float(updated.price)
            finally:
                db_b.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(worker_b)
            assert started.wait(timeout=5)
            assert _wait_for_blocked_pid(b_pids, timeout=5.0)
            svc_a.title = f"Fresh Title {cenv['tag']}"
            db_a.commit()
            title_b, price_b = fut.result(timeout=5)
            assert title_b == f"Fresh Title {cenv['tag']}"
            assert price_b == 18000.0
    finally:
        db_a.close()


def test_concurrent_service_rename_then_delete_records_fresh_title(cenv):
    db = SessionLocal()
    try:
        svc = Service(
            provider_id=cenv["vendor_id"],
            title=f"Initial Name {cenv['tag']}",
            category="Venue",
            price=Decimal("5000.00"),
            duration_minutes=60,
            is_active=True,
        )
        db.add(svc)
        db.commit()
        svc_id = svc.id
    finally:
        db.close()

    db_a = SessionLocal()
    db_b = SessionLocal()
    started = threading.Event()
    b_pids: list[int] = []
    try:
        svc_a = db_a.scalar(select(Service).where(Service.id == svc_id).with_for_update())
        svc_b_preloaded = db_b.get(Service, svc_id)
        assert svc_b_preloaded.title == f"Initial Name {cenv['tag']}"

        def worker_delete():
            try:
                b_pids.append(db_b.execute(text("SELECT pg_backend_pid()")).scalar())
                started.set()
                delete_service(db_b, service=svc_b_preloaded, actor_id=cenv["prov_u_id"])
            finally:
                db_b.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(worker_delete)
            assert started.wait(timeout=5)
            assert _wait_for_blocked_pid(b_pids, timeout=5.0)
            svc_a.title = f"Renamed Before Delete {cenv['tag']}"
            db_a.commit()
            fut.result(timeout=5)
    finally:
        db_a.close()

    db = SessionLocal()
    try:
        assert db.get(Service, svc_id) is None
        log = db.scalar(
            select(ActivityLog).where(
                ActivityLog.action_type == "service_deleted",
                ActivityLog.entity_id == svc_id,
            )
        )
        assert log is not None
        assert f"Renamed Before Delete {cenv['tag']}" in log.description
    finally:
        db.close()


def test_concurrent_provider_approval_with_preloaded_orm(cenv):
    db = SessionLocal()
    try:
        app_row = ProviderApplication(
            user_id=cenv["target_u_id"],
            business_name=f"Preload Studio {cenv['tag']}",
            contact_person="Owner",
            email=cenv["target_email"],
            phone="+919876543211",
            service_category="Photography",
            business_location="Mumbai",
            business_description="Preloaded identity-map approval concurrency test.",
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

    def approve_worker():
        db_w = SessionLocal()
        try:
            # Deliberately preload stale pending ORM instance into identity map!
            preloaded = db_w.get(ProviderApplication, app_id)
            assert preloaded.status == "pending"
            barrier.wait(timeout=5)
            review_provider_application(
                db_w,
                application_id=app_id,
                reviewer_id=cenv["admin_id"],
                decision="approved",
            )
            return "approved"
        except ValueError:
            return "already_processed"
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: approve_worker(), range(2)))

    assert results == ["already_processed", "approved"], results


def test_concurrent_wrong_otp_attempts_no_lost_update(cenv):
    real_otp = "246810"
    wrong_otp = "135791"
    db = SessionLocal()
    try:
        challenge = OtpChallenge(
            user_id=cenv["target_u_id"],
            destination=cenv["target_email"],
            purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
            code_hash=hash_otp_code(real_otp, cenv["target_email"], OTP_PURPOSE_REGISTRATION_EMAIL),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            attempts=0,
            max_attempts=5,
            resend_available_at=datetime.now(timezone.utc) + timedelta(seconds=60),
        )
        db.add(challenge)
        db.commit()
        cid = challenge.id
    finally:
        db.close()

    barrier = threading.Barrier(5)

    def wrong_worker():
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            verify_otp_challenge(
                db_w,
                destination=cenv["target_email"],
                purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
                code=wrong_otp,
                user_id=cenv["target_u_id"],
            )
            return "unexpected_ok"
        except OtpError as err:
            return err.code
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=5) as pool:
        codes = list(pool.map(lambda _: wrong_worker(), range(5)))

    assert sorted(codes).count("otp_invalid") == 4, codes
    assert sorted(codes).count("otp_max_attempts") == 1, codes

    db = SessionLocal()
    try:
        row = db.get(OtpChallenge, cid)
        assert row.attempts == 5
        assert row.consumed_at is not None
    finally:
        db.close()


def test_concurrent_valid_otp_consumption_single_success(cenv):
    real_otp = "112233"
    db = SessionLocal()
    try:
        db.add(
            OtpChallenge(
                user_id=cenv["target_u_id"],
                destination=cenv["target_email"],
                purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
                code_hash=hash_otp_code(real_otp, cenv["target_email"], OTP_PURPOSE_REGISTRATION_EMAIL),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                attempts=0,
                max_attempts=5,
                resend_available_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        db.commit()
    finally:
        db.close()

    barrier = threading.Barrier(2)

    def valid_worker():
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            verify_otp_challenge(
                db_w,
                destination=cenv["target_email"],
                purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
                code=real_otp,
                user_id=cenv["target_u_id"],
            )
            db_w.commit()
            return "ok"
        except OtpError as err:
            db_w.rollback()
            return err.code
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: valid_worker(), range(2)))

    assert results == ["ok", "otp_not_found"], results


def test_concurrent_refresh_rotation_and_reuse_detection(cenv):
    db = SessionLocal()
    try:
        raw_refresh, _ = create_refresh_session(db, cenv["target_u_id"], remember_me=False)
        db.commit()
    finally:
        db.close()

    barrier = threading.Barrier(2)

    def rotate_worker():
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            _, new_refresh, _, _ = rotate_refresh_session(db_w, raw_refresh)
            return ("ok", new_refresh)
        except ValueError:
            return ("revoked", None)
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: rotate_worker(), range(2)))

    outcomes = sorted(r[0] for r in results)
    assert outcomes == ["ok", "revoked"], results

    # Reuse detection MUST have revoked the newly minted session as well!
    db = SessionLocal()
    try:
        active_sessions = list(
            db.scalars(
                select(RefreshSession).where(
                    RefreshSession.user_id == cenv["target_u_id"],
                    RefreshSession.revoked_at.is_(None),
                )
            ).all()
        )
        assert active_sessions == []
    finally:
        db.close()


def test_concurrent_password_reset_single_use(cenv):
    raw_token = generate_opaque_token(32)
    db = SessionLocal()
    try:
        db.add(
            PasswordResetToken(
                user_id=cenv["target_u_id"],
                token_hash=hash_token(raw_token),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
            )
        )
        db.commit()
    finally:
        db.close()

    barrier = threading.Barrier(2)

    def reset_worker(new_pw: str):
        db_w = SessionLocal()
        try:
            barrier.wait(timeout=5)
            reset_password_with_token(db_w, raw_token, new_pw)
            return ("ok", new_pw)
        except ValueError:
            return ("used", None)
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reset_worker, ["WinnerPass@1", "WinnerPass@2"]))

    assert sorted(r[0] for r in results) == ["ok", "used"], results
    winning_pw = next(r[1] for r in results if r[0] == "ok")

    db = SessionLocal()
    try:
        user = db.get(User, cenv["target_u_id"])
        assert verify_password(winning_pw, user.password_hash)
    finally:
        db.close()


def test_concurrent_admin_role_updates_serialize_cleanly(cenv):
    barrier = threading.Barrier(2)

    def role_worker(new_roles: list[str]):
        db_w = SessionLocal()
        try:
            admin = db_w.get(User, cenv["admin_id"])
            target = db_w.get(User, cenv["target_u_id"])
            barrier.wait(timeout=5)
            update_user_account(
                db_w,
                target_user=target,
                actor=admin,
                actor_roles=[ROLE_SUPER_ADMIN],
                roles=new_roles,
            )
            return ("ok", set(new_roles))
        finally:
            db_w.close()

    desired_a = [ROLE_END_USER, ROLE_MODERATOR]
    desired_b = [ROLE_END_USER, ROLE_SERVICE_PROVIDER]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(role_worker, [desired_a, desired_b]))

    assert all(r[0] == "ok" for r in results)

    # Final roles must be strictly one of the two complete sets (never corrupted/merged/empty!)
    db = SessionLocal()
    try:
        final_roles = set(
            db.scalars(
                select(Role.name)
                .join(user_roles, Role.id == user_roles.c.role_id)
                .where(user_roles.c.user_id == cenv["target_u_id"])
            ).all()
        )
        assert final_roles in (set(desired_a), set(desired_b)), final_roles
    finally:
        db.close()
