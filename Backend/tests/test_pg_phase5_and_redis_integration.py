"""
Real PostgreSQL & Redis integration tests against the isolated wsegvp-test
Docker stack (127.0.0.1:55432 / wsegvp_test and 127.0.0.1:56379).

Covers:
1. Phase 5 M-5 ownership transfer race under real PostgreSQL row-level locking
   using two independent connections and deterministic threading.Event sync.
2. Live Redis integration tests for RateLimiter:
   - PING connectivity
   - Atomic SLIDING_WINDOW_LUA enforcement
   - Rejected bursts do NOT extend sorted-set cardinality or key TTL
   - Concurrent multi-thread & two-worker shared limits
   - Reconnection recovery after simulated transient failure
   - Production fail-closed RateLimitUnavailableError when Redis is unreachable
   - Strictly cleans up only its own UUID-prefixed keys (never FLUSHDB).
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import os
import sys
import threading
import time
from uuid import uuid4

import pytest
import redis
from sqlalchemy import delete, select

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.config import settings
from app.core.constants import ROLE_SERVICE_PROVIDER
from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models import (
    ActivityLog,
    Role,
    Service,
    User,
    VendorProfile,
    user_roles,
)
from app.services.provider_service import delete_service, update_service
from app.services.rate_limit_service import (
    RateLimiter,
    RateLimitExceeded,
    RateLimitUnavailableError,
)
from tests.db_guard import validate_test_redis_url


def _create_provider_user(db, email: str) -> User:
    user = User(
        first_name="PG",
        last_name="Owner",
        email=email,
        password_hash=hash_password("TestPass@123"),
        is_active=True,
        is_verified=True,
        is_suspended=False,
        email_verified_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.flush()
    role = db.scalar(select(Role).where(Role.name == ROLE_SERVICE_PROVIDER))
    assert role is not None
    db.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))
    return user


# ---------------------------------------------------------------------------
# Phase 5 M-5: Real PostgreSQL Ownership-Transfer Concurrency Proof
# ---------------------------------------------------------------------------


def test_real_pg_ownership_transfer_blocks_and_denies_former_owner():
    suffix = uuid4().hex[:10]
    setup_db = SessionLocal()
    try:
        owner1 = _create_provider_user(setup_db, f"pg_own1_{suffix}@example.com")
        owner2 = _create_provider_user(setup_db, f"pg_own2_{suffix}@example.com")
        vendor = VendorProfile(
            user_id=owner1.id,
            business_name=f"PG Lock Hall {suffix}",
            contact_person="PG Contact",
            email=f"vendor_{suffix}@example.com",
            phone="9999900001",
            service_category="Venue",
            business_location="Test City",
            business_description="Synthetic vendor for ownership lock concurrency test.",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        setup_db.add(vendor)
        setup_db.flush()
        service = Service(
            provider_id=vendor.id,
            title=f"Original Title {suffix}",
            category="Venue",
            price=Decimal("12000.00"),
            duration_minutes=120,
            is_active=True,
        )
        setup_db.add(service)
        setup_db.commit()
        owner1_id, owner2_id, vendor_id, service_id = (
            owner1.id,
            owner2.id,
            vendor.id,
            service.id,
        )
    finally:
        setup_db.close()

    try:
        locked_for_transfer = threading.Event()
        stale_ready = threading.Event()
        errors: list[Exception] = []

        def _transfer_worker():
            db_t = SessionLocal()
            try:
                vp = db_t.scalar(
                    select(VendorProfile)
                    .where(VendorProfile.id == vendor_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                locked_for_transfer.set()
                assert stale_ready.wait(timeout=5)
                # Hold FOR UPDATE briefly so update_service actually waits on the lock
                time.sleep(0.15)
                vp.user_id = owner2_id
                db_t.commit()
            except Exception as exc:
                db_t.rollback()
                errors.append(exc)
            finally:
                db_t.close()

        def _former_owner_update_worker():
            db_u = SessionLocal()
            try:
                # Preload stale ORM objects BEFORE ownership transfer commits
                stale_service = db_u.get(Service, service_id)
                _ = db_u.get(VendorProfile, vendor_id)
                assert locked_for_transfer.wait(timeout=5)
                stale_ready.set()
                # Must block on vendor_profiles FOR SHARE until transfer commits,
                # then re-read fresh user_id=owner2_id and raise PermissionError!
                update_service(
                    db=db_u,
                    service=stale_service,
                    updates={"title": "Hijacked After Transfer"},
                    actor_id=owner1_id,
                    is_super_admin=False,
                )
            except Exception as exc:
                errors.append(exc)
            finally:
                db_u.close()

        t_transfer = threading.Thread(target=_transfer_worker)
        t_update = threading.Thread(target=_former_owner_update_worker)
        t_transfer.start()
        t_update.start()
        t_transfer.join(timeout=10)
        t_update.join(timeout=10)

        assert len(errors) == 1
        assert isinstance(errors[0], PermissionError)

        # Former owner delete must also be rejected cleanly
        verify_db = SessionLocal()
        try:
            fresh_svc = verify_db.get(Service, service_id)
            assert fresh_svc is not None
            assert fresh_svc.title == f"Original Title {suffix}"
            with pytest.raises(PermissionError):
                delete_service(
                    db=verify_db,
                    service=fresh_svc,
                    actor_id=owner1_id,
                    is_super_admin=False,
                )
        finally:
            verify_db.close()
    finally:
        cleanup_db = SessionLocal()
        try:
            cleanup_db.execute(delete(ActivityLog).where(ActivityLog.provider_id == vendor_id))
            cleanup_db.execute(delete(Service).where(Service.id == service_id))
            cleanup_db.execute(delete(VendorProfile).where(VendorProfile.id == vendor_id))
            cleanup_db.execute(delete(User).where(User.id.in_([owner1_id, owner2_id])))
            cleanup_db.commit()
        finally:
            cleanup_db.close()


# ---------------------------------------------------------------------------
# Real Redis Integration Tests (127.0.0.1:56379 ONLY)
# ---------------------------------------------------------------------------


def _get_live_test_redis():
    redis_url = validate_test_redis_url(os.getenv("TEST_REDIS_URL"))
    client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2.0)
    assert client.ping() is True
    return redis_url, client


def test_live_redis_atomic_lua_no_window_extension_and_multi_worker(monkeypatch):
    redis_url, raw_client = _get_live_test_redis()
    prefix = f"itest:{uuid4().hex[:10]}"
    created_keys: list[str] = []

    monkeypatch.setattr(settings, "redis_url", redis_url)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "redis_retry_cooldown_seconds", 1)

    try:
        # 1. Rejected bursts MUST NOT add sorted-set members or extend TTL
        burst_key = f"{prefix}:burst"
        redis_burst_key = f"rl:{burst_key}"
        created_keys.append(redis_burst_key)

        limiter_a = RateLimiter()
        limiter_b = RateLimiter()

        limiter_a.check(burst_key, max_requests=2, window_seconds=30)
        limiter_b.check(burst_key, max_requests=2, window_seconds=30)
        count_before = raw_client.zcard(redis_burst_key)
        pttl_before = raw_client.pttl(redis_burst_key)
        assert count_before == 2
        assert pttl_before > 0

        time.sleep(0.25)
        for _ in range(5):
            with pytest.raises(RateLimitExceeded) as exc_info:
                limiter_a.check(burst_key, max_requests=2, window_seconds=30)
            assert 1 <= exc_info.value.retry_after_seconds <= 30

        assert raw_client.zcard(redis_burst_key) == 2
        assert raw_client.pttl(redis_burst_key) <= pttl_before

        # 2. Atomic multi-thread & two-worker shared limit against live Redis
        conc_key = f"{prefix}:conc"
        created_keys.append(f"rl:{conc_key}")

        def _try_check(idx: int) -> bool:
            worker = limiter_a if idx % 2 == 0 else limiter_b
            try:
                worker.check(conc_key, max_requests=5, window_seconds=30)
                return True
            except RateLimitExceeded:
                return False

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_try_check, range(25)))

        assert sum(results) == 5
        assert results.count(False) == 20
        assert raw_client.zcard(f"rl:{conc_key}") == 5

        # 3. Reconnection recovery after simulated failure + cooldown
        rec_key = f"{prefix}:recover"
        created_keys.append(f"rl:{rec_key}")
        flaky_attempts = {"calls": 0}

        def _flaky_factory(url: str):
            flaky_attempts["calls"] += 1
            if flaky_attempts["calls"] == 1:
                raise ConnectionError("simulated transient outage")
            return redis.Redis.from_url(url, decode_responses=True, socket_timeout=2.0)

        recovering = RateLimiter(redis_factory=_flaky_factory)
        with pytest.raises(RateLimitUnavailableError):
            recovering.check(rec_key, max_requests=3, window_seconds=30)

        # Wait past 1s cooldown and confirm automatic reconnect succeeds on live Redis
        time.sleep(1.1)
        recovering.check(rec_key, max_requests=3, window_seconds=30)
        assert flaky_attempts["calls"] == 2
        assert raw_client.zcard(f"rl:{rec_key}") == 1

        # 4. Production fail-closed when Redis port is unreachable
        monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:56399/0")
        unreachable = RateLimiter()
        with pytest.raises(RateLimitUnavailableError):
            unreachable.check(f"{prefix}:down", max_requests=5, window_seconds=30)
    finally:
        if created_keys:
            raw_client.delete(*created_keys)
        raw_client.close()
