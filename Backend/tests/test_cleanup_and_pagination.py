"""
Isolated SQLite-backed unit and API tests for Phase 4:
- M-2: Expired data cleanup service & dry-run CLI
- M-3: Stable pagination & N+1 avoidance on /bookings and /issues

Zero connections or writes to the live PostgreSQL database.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
import sys
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api.deps import get_current_user
from app.api.v1.endpoints import bookings as bookings_endpoint
from app.api.v1.endpoints import issues as issues_endpoint
from app.core.constants import OTP_PURPOSE_REGISTRATION_EMAIL
from app.database import cleanup as cleanup_cli
from app.database.session import get_db
from app.main import app
from app.models.booking import Booking
from app.models.event import Event
from app.models.idempotency_key import IdempotencyKey
from app.models.otp_challenge import OtpChallenge
from app.models.password_reset_token import PasswordResetToken
from app.models.provider_resource import ProviderResource
from app.models.refresh_session import RefreshSession
from app.models.reported_issue import ReportedIssue
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.services.cleanup_service import cleanup_expired_records


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


# SQLite table DDL matching the exact ORM columns needed for isolated testing
# (avoids PostgreSQL-only ExcludeConstraint / column-specific SET NULL DDL).
_SQLITE_SCHEMA_STATEMENTS = [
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
    CREATE TABLE events (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) NOT NULL REFERENCES users(id),
        title VARCHAR(160) NOT NULL,
        event_type VARCHAR(80) NOT NULL DEFAULT 'Wedding',
        event_date DATE,
        location VARCHAR(200),
        guest_count INTEGER NOT NULL DEFAULT 0,
        budget NUMERIC(12,2) NOT NULL DEFAULT 0,
        status VARCHAR(30) NOT NULL DEFAULT 'planning',
        notes TEXT,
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
    CREATE TABLE bookings (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) NOT NULL REFERENCES users(id),
        provider_id CHAR(32) NOT NULL REFERENCES vendor_profiles(id),
        event_id CHAR(32) REFERENCES events(id),
        service_id CHAR(32) REFERENCES services(id),
        resource_id CHAR(32) REFERENCES provider_resources(id),
        booking_date DATE NOT NULL,
        slot_start DATETIME,
        slot_end DATETIME,
        amount NUMERIC(12,2) NOT NULL DEFAULT 0,
        status VARCHAR(20) NOT NULL DEFAULT 'pending',
        notes TEXT,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE reported_issues (
        id CHAR(32) PRIMARY KEY,
        reporter_id CHAR(32) NOT NULL REFERENCES users(id),
        subject VARCHAR(160) NOT NULL,
        description TEXT NOT NULL,
        target_type VARCHAR(50),
        target_id CHAR(32),
        status VARCHAR(20) NOT NULL DEFAULT 'open',
        resolution_notes TEXT,
        resolved_by CHAR(32) REFERENCES users(id),
        resolved_at DATETIME,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE idempotency_keys (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) NOT NULL REFERENCES users(id),
        endpoint VARCHAR(100) NOT NULL,
        idempotency_key VARCHAR(128) NOT NULL,
        request_hash VARCHAR(64) NOT NULL,
        status VARCHAR(20) NOT NULL,
        response_status INTEGER,
        response_body JSON,
        resource_booking_id CHAR(32) REFERENCES bookings(id),
        expires_at DATETIME NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE refresh_sessions (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) NOT NULL REFERENCES users(id),
        token_hash VARCHAR(64) NOT NULL UNIQUE,
        expires_at DATETIME NOT NULL,
        revoked_at DATETIME,
        created_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE otp_challenges (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) REFERENCES users(id),
        destination VARCHAR(255) NOT NULL,
        purpose VARCHAR(50) NOT NULL,
        code_hash VARCHAR(64) NOT NULL,
        expires_at DATETIME NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 5,
        resend_available_at DATETIME NOT NULL,
        consumed_at DATETIME,
        created_at DATETIME NOT NULL
    )
    """,
    """
    CREATE TABLE password_reset_tokens (
        id CHAR(32) PRIMARY KEY,
        user_id CHAR(32) NOT NULL REFERENCES users(id),
        token_hash VARCHAR(64) NOT NULL UNIQUE,
        expires_at DATETIME NOT NULL,
        used_at DATETIME,
        created_at DATETIME NOT NULL
    )
    """,
]


@pytest.fixture
def isolated_env():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        for ddl in _SQLITE_SCHEMA_STATEMENTS:
            conn.exec_driver_sql(ddl)

    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestSession()

    now = datetime(2026, 12, 29, 6, 0, 0, tzinfo=timezone.utc)

    def _mk_user(first: str, last: str, email: str) -> User:
        u = User(
            id=uuid4(),
            first_name=first,
            last_name=last,
            email=email,
            password_hash="not-a-real-hash",
            is_active=True,
            is_verified=True,
            is_suspended=False,
            created_at=now,
            updated_at=now,
        )
        db.add(u)
        db.flush()
        return u

    customer1 = _mk_user("Asha", "Customer", "asha@example.com")
    customer2 = _mk_user("Rohan", "Guest", "rohan@example.com")
    provider_user = _mk_user("Maya", "Vendor", "maya@example.com")
    staff_user = _mk_user("Admin", "Staff", "admin@example.com")

    vendor = VendorProfile(
        id=uuid4(),
        user_id=provider_user.id,
        business_name="Maya Decor",
        service_category="Decor",
        timezone="Asia/Kolkata",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(vendor)
    db.flush()

    resource = ProviderResource(
        id=uuid4(),
        provider_id=vendor.id,
        name="Main Team",
        resource_type="team",
        slot_interval_minutes=30,
        is_default=True,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    service = Service(
        id=uuid4(),
        provider_id=vendor.id,
        title="Wedding Stage",
        category="Decor",
        price=Decimal("10000.00"),
        duration_minutes=120,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    ev = Event(
        id=uuid4(),
        user_id=customer1.id,
        title="Asha Wedding",
        event_type="Wedding",
        created_at=now,
        updated_at=now,
    )
    db.add_all([resource, service, ev])
    db.commit()

    yield {
        "engine": engine,
        "Session": TestSession,
        "db": db,
        "now": now,
        "customer1": customer1,
        "customer2": customer2,
        "provider_user": provider_user,
        "staff_user": staff_user,
        "vendor": vendor,
        "resource": resource,
        "service": service,
        "event": ev,
    }

    db.close()
    engine.dispose()


# ---------------------------------------------------------------------------
# PART A: Expired Data Cleanup Tests (M-2)
# ---------------------------------------------------------------------------


def test_cleanup_retention_dry_run_execute_and_idempotency(isolated_env):
    db = isolated_env["db"]
    now = isolated_env["now"]
    u1 = isolated_env["customer1"]
    past = now - timedelta(hours=1)
    future = now + timedelta(hours=1)

    # idempotency_keys: 2 expired (completed + abandoned in_progress), 1 unexpired
    idem_exp_done = IdempotencyKey(
        id=uuid4(), user_id=u1.id, endpoint="POST /bookings",
        idempotency_key="exp-done", request_hash="a" * 64, status="completed",
        response_status=201, response_body={"ok": True}, expires_at=past,
        created_at=past, updated_at=past,
    )
    idem_exp_prog = IdempotencyKey(
        id=uuid4(), user_id=u1.id, endpoint="POST /bookings",
        idempotency_key="exp-prog", request_hash="b" * 64, status="in_progress",
        expires_at=past, created_at=past, updated_at=past,
    )
    idem_active = IdempotencyKey(
        id=uuid4(), user_id=u1.id, endpoint="POST /bookings",
        idempotency_key="active", request_hash="c" * 64, status="completed",
        response_status=201, response_body={"ok": True}, expires_at=future,
        created_at=now, updated_at=now,
    )

    # refresh_sessions: 1 expired active, 1 expired revoked -> DELETE
    # 1 unexpired active, 1 unexpired revoked (reuse detection!) -> KEEP
    rs_exp = RefreshSession(
        id=uuid4(), user_id=u1.id, token_hash="1" * 64,
        expires_at=past, revoked_at=None, created_at=past,
    )
    rs_exp_rev = RefreshSession(
        id=uuid4(), user_id=u1.id, token_hash="2" * 64,
        expires_at=past, revoked_at=past, created_at=past,
    )
    rs_live = RefreshSession(
        id=uuid4(), user_id=u1.id, token_hash="3" * 64,
        expires_at=future, revoked_at=None, created_at=now,
    )
    rs_live_rev = RefreshSession(
        id=uuid4(), user_id=u1.id, token_hash="4" * 64,
        expires_at=future, revoked_at=now, created_at=now,
    )

    # otp_challenges:
    # - expired & cooldown elapsed -> DELETE
    # - expired BUT resend_available_at in future -> KEEP
    # - unexpired consumed -> KEEP
    # - unexpired active -> KEEP
    otp_exp = OtpChallenge(
        id=uuid4(), user_id=u1.id, destination=u1.email,
        purpose=OTP_PURPOSE_REGISTRATION_EMAIL, code_hash="5" * 64,
        expires_at=past, resend_available_at=past, consumed_at=past, created_at=past,
    )
    otp_exp_cooldown = OtpChallenge(
        id=uuid4(), user_id=u1.id, destination=u1.email,
        purpose=OTP_PURPOSE_REGISTRATION_EMAIL, code_hash="6" * 64,
        expires_at=past, resend_available_at=future, consumed_at=None, created_at=past,
    )
    otp_live_consumed = OtpChallenge(
        id=uuid4(), user_id=u1.id, destination=u1.email,
        purpose=OTP_PURPOSE_REGISTRATION_EMAIL, code_hash="7" * 64,
        expires_at=future, resend_available_at=past, consumed_at=now, created_at=now,
    )
    otp_live = OtpChallenge(
        id=uuid4(), user_id=u1.id, destination=u1.email,
        purpose=OTP_PURPOSE_REGISTRATION_EMAIL, code_hash="8" * 64,
        expires_at=future, resend_available_at=future, consumed_at=None, created_at=now,
    )

    # password_reset_tokens:
    # - expired unused & expired used -> DELETE
    # - unexpired used & unexpired unused -> KEEP
    prt_exp = PasswordResetToken(
        id=uuid4(), user_id=u1.id, token_hash="9" * 64,
        expires_at=past, used_at=None, created_at=past,
    )
    prt_exp_used = PasswordResetToken(
        id=uuid4(), user_id=u1.id, token_hash="a1" * 32,
        expires_at=past, used_at=past, created_at=past,
    )
    prt_live_used = PasswordResetToken(
        id=uuid4(), user_id=u1.id, token_hash="b1" * 32,
        expires_at=future, used_at=now, created_at=now,
    )
    prt_live = PasswordResetToken(
        id=uuid4(), user_id=u1.id, token_hash="c1" * 32,
        expires_at=future, used_at=None, created_at=now,
    )

    db.add_all([
        idem_exp_done, idem_exp_prog, idem_active,
        rs_exp, rs_exp_rev, rs_live, rs_live_rev,
        otp_exp, otp_exp_cooldown, otp_live_consumed, otp_live,
        prt_exp, prt_exp_used, prt_live_used, prt_live,
    ])
    db.commit()

    # 1. Default dry-run reports exact eligible counts and deletes NOTHING
    dry_summary = cleanup_expired_records(db, now=now)
    assert dry_summary["dry_run"] is True
    assert dry_summary["counts"] == {
        "idempotency_keys": 2,
        "refresh_sessions": 2,
        "otp_challenges": 1,
        "password_reset_tokens": 2,
    }
    assert dry_summary["total"] == 7
    assert len(db.scalars(select(IdempotencyKey)).all()) == 3
    assert len(db.scalars(select(RefreshSession)).all()) == 4
    assert len(db.scalars(select(OtpChallenge)).all()) == 4
    assert len(db.scalars(select(PasswordResetToken)).all()) == 4

    # 2. Execute removes strictly eligible expired rows and retains protected rows
    exec_summary = cleanup_expired_records(db, dry_run=False, batch_size=2, now=now)
    assert exec_summary["dry_run"] is False
    assert exec_summary["counts"] == {
        "idempotency_keys": 2,
        "refresh_sessions": 2,
        "otp_challenges": 1,
        "password_reset_tokens": 2,
    }
    assert {r.id for r in db.scalars(select(IdempotencyKey)).all()} == {idem_active.id}
    assert {r.id for r in db.scalars(select(RefreshSession)).all()} == {rs_live.id, rs_live_rev.id}
    assert {r.id for r in db.scalars(select(OtpChallenge)).all()} == {
        otp_exp_cooldown.id,
        otp_live_consumed.id,
        otp_live.id,
    }
    assert {r.id for r in db.scalars(select(PasswordResetToken)).all()} == {
        prt_live_used.id,
        prt_live.id,
    }

    # 3. Repeated cleanup is idempotent
    repeat = cleanup_expired_records(db, dry_run=False, now=now)
    assert repeat["total"] == 0


def test_cleanup_batching_and_rollback_and_cli_defaults(isolated_env, capsys):
    db = isolated_env["db"]
    now = isolated_env["now"]
    u1 = isolated_env["customer1"]
    past = now - timedelta(hours=2)

    for idx in range(5):
        db.add(
            RefreshSession(
                id=uuid4(),
                user_id=u1.id,
                token_hash=f"{idx:064d}",
                expires_at=past + timedelta(minutes=idx),
                created_at=past,
            )
        )
    db.commit()

    # max_batches=1 with batch_size=2 deletes strictly 2 rows
    partial = cleanup_expired_records(
        db, dry_run=False, batch_size=2, max_batches=1, now=now
    )
    assert partial["counts"]["refresh_sessions"] == 2
    assert partial["batches_executed"]["refresh_sessions"] == 1
    assert len(db.scalars(select(RefreshSession)).all()) == 3

    # Validation guards
    with pytest.raises(ValueError):
        cleanup_expired_records(db, batch_size=0, now=now)
    with pytest.raises(ValueError):
        cleanup_expired_records(db, max_batches=0, now=now)
    with pytest.raises(ValueError):
        cleanup_expired_records(db, now=datetime(2026, 1, 1))  # naive timestamp

    # Failure rollback keeps remaining rows intact
    original_execute = db.execute

    def _fail_delete(stmt, *args, **kwargs):
        if str(stmt).lstrip().upper().startswith("DELETE"):
            raise RuntimeError("simulated database failure")
        return original_execute(stmt, *args, **kwargs)

    with patch.object(db, "execute", side_effect=_fail_delete):
        with pytest.raises(RuntimeError, match="simulated database failure"):
            cleanup_expired_records(db, dry_run=False, batch_size=2, now=now)
    assert len(db.scalars(select(RefreshSession)).all()) == 3

    # CLI defaults to dry-run (zero deletions) and rejects conflicting flags
    with patch.object(cleanup_cli, "SessionLocal", isolated_env["Session"]):
        code = cleanup_cli.main([])
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["dry_run"] is True
        assert payload["counts"]["refresh_sessions"] == 3

    with pytest.raises(SystemExit):
        cleanup_cli.main(["--dry-run", "--execute"])


# ---------------------------------------------------------------------------
# PART B: Pagination, Tie-Breaker, RBAC & N+1 Tests (M-3)
# ---------------------------------------------------------------------------


def _make_api_client(isolated_env, monkeypatch):
    state = {"user": isolated_env["customer1"], "roles": ["end_user"]}

    def _override_db():
        yield isolated_env["db"]

    def _override_user():
        return state["user"]

    monkeypatch.setattr(
        bookings_endpoint,
        "get_user_role_names",
        lambda db, uid: list(state["roles"]),
    )
    monkeypatch.setattr(
        issues_endpoint,
        "get_user_role_names",
        lambda db, uid: list(state["roles"]),
    )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    client = TestClient(app)
    return client, state


def test_bookings_pagination_filters_rbac_and_no_n_plus_one(isolated_env, monkeypatch):
    db = isolated_env["db"]
    now = isolated_env["now"]
    c1 = isolated_env["customer1"]
    c2 = isolated_env["customer2"]
    prov_user = isolated_env["provider_user"]
    staff = isolated_env["staff_user"]
    vendor = isolated_env["vendor"]
    res = isolated_env["resource"]
    svc = isolated_env["service"]
    ev = isolated_env["event"]

    # 5 bookings with IDENTICAL created_at to prove unique id tie-breaker stability
    for i in range(5):
        db.add(
            Booking(
                id=uuid4(),
                user_id=c1.id,
                provider_id=vendor.id,
                event_id=ev.id,
                service_id=svc.id,
                resource_id=res.id,
                booking_date=date(2026, 12, 30),
                slot_start=now + timedelta(days=1, hours=i * 2),
                slot_end=now + timedelta(days=1, hours=i * 2 + 1),
                amount=Decimal("10000.00"),
                status="pending" if i < 3 else "confirmed",
                created_at=now,
                updated_at=now,
            )
        )
    # 1 booking for customer2 (must stay hidden from customer1!)
    c2_booking = Booking(
        id=uuid4(),
        user_id=c2.id,
        provider_id=vendor.id,
        service_id=svc.id,
        resource_id=res.id,
        booking_date=date(2026, 12, 31),
        amount=Decimal("10000.00"),
        status="pending",
        created_at=now - timedelta(minutes=5),
        updated_at=now - timedelta(minutes=5),
    )
    db.add(c2_booking)
    db.commit()

    client, state = _make_api_client(isolated_env, monkeypatch)
    try:
        # Invalid pagination parameters rejected
        assert client.get("/api/v1/bookings?limit=0").status_code == 422
        assert client.get("/api/v1/bookings?limit=101").status_code == 422
        assert client.get("/api/v1/bookings?offset=-1").status_code == 422

        # Customer1 sees only their 5 bookings, deterministic across pages
        p1 = client.get("/api/v1/bookings?limit=2&offset=0").json()
        p2 = client.get("/api/v1/bookings?limit=2&offset=2").json()
        p3 = client.get("/api/v1/bookings?limit=2&offset=4").json()
        assert (p1["total"], p1["limit"], p1["offset"]) == (5, 2, 0)
        assert (len(p1["items"]), len(p2["items"]), len(p3["items"])) == (2, 2, 1)
        all_ids = [b["id"] for page in (p1, p2, p3) for b in page["items"]]
        assert len(set(all_ids)) == 5
        assert str(c2_booking.id) not in all_ids

        # Status filter works accurately with total count
        filtered = client.get("/api/v1/bookings?status=confirmed").json()
        assert filtered["total"] == 2
        assert all(item["status"] == "confirmed" for item in filtered["items"])

        # Empty result set
        empty = client.get("/api/v1/bookings?status=cancelled").json()
        assert empty == {"items": [], "total": 0, "limit": 20, "offset": 0}

        # Provider owner sees all 6 bookings; verify constant bounded query count (no N+1)
        state["user"] = prov_user
        state["roles"] = ["service_provider"]
        query_count = [0]

        def _count_queries(conn, cursor, statement, parameters, context, executemany):
            query_count[0] += 1

        event.listen(isolated_env["engine"], "before_cursor_execute", _count_queries)
        try:
            prov_page = client.get("/api/v1/bookings?limit=100&offset=0").json()
        finally:
            event.remove(isolated_env["engine"], "before_cursor_execute", _count_queries)

        assert prov_page["total"] == 6
        assert len(prov_page["items"]) == 6
        # 1 vendor lookup + 1 count + 1 page select + up to 5 batched IN lookups = <= 8 queries
        # (vs 33+ queries with the old N+1 per-row db.get loop!)
        assert query_count[0] <= 10

        # Staff also sees all 6 bookings
        state["user"] = staff
        state["roles"] = ["super_admin"]
        assert client.get("/api/v1/bookings").json()["total"] == 6
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_issues_pagination_filters_rbac_and_no_n_plus_one(isolated_env, monkeypatch):
    db = isolated_env["db"]
    now = isolated_env["now"]
    c1 = isolated_env["customer1"]
    c2 = isolated_env["customer2"]
    staff = isolated_env["staff_user"]

    for i in range(4):
        db.add(
            ReportedIssue(
                id=uuid4(),
                reporter_id=c1.id,
                subject=f"Issue {i}",
                description="Detailed description for testing pagination.",
                status="open" if i < 2 else "resolved",
                created_at=now,
                updated_at=now,
            )
        )
    db.add(
        ReportedIssue(
            id=uuid4(),
            reporter_id=c2.id,
            subject="Other user issue",
            description="Should only be visible to staff and reporter.",
            status="open",
            created_at=now,
            updated_at=now,
        )
    )
    db.commit()

    client, state = _make_api_client(isolated_env, monkeypatch)
    try:
        assert client.get("/api/v1/issues?limit=0").status_code == 422
        assert client.get("/api/v1/issues?limit=101").status_code == 422
        assert client.get("/api/v1/issues?offset=-1").status_code == 422

        # Customer1 sees only their 4 issues across deterministic pages
        p1 = client.get("/api/v1/issues?limit=2&offset=0").json()
        p2 = client.get("/api/v1/issues?limit=2&offset=2").json()
        assert (p1["total"], len(p1["items"]), len(p2["items"])) == (4, 2, 2)
        seen = [item["id"] for item in p1["items"] + p2["items"]]
        assert len(set(seen)) == 4

        # Status filter works
        open_res = client.get("/api/v1/issues?status=open").json()
        assert open_res["total"] == 2

        # Empty result set
        empty = client.get("/api/v1/issues?status=dismissed").json()
        assert empty == {"items": [], "total": 0, "limit": 20, "offset": 0}

        # Staff sees all 5 issues with constant bounded query count (1 batched reporter lookup)
        state["user"] = staff
        state["roles"] = ["moderator"]
        query_count = [0]

        def _count_queries(conn, cursor, statement, parameters, context, executemany):
            query_count[0] += 1

        event.listen(isolated_env["engine"], "before_cursor_execute", _count_queries)
        try:
            staff_page = client.get("/api/v1/issues?limit=100&offset=0").json()
        finally:
            event.remove(isolated_env["engine"], "before_cursor_execute", _count_queries)

        assert staff_page["total"] == 5
        assert len(staff_page["items"]) == 5
        assert query_count[0] <= 5
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
