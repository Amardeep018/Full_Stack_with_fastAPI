"""
Isolated unit and API tests for H-1, H-2, and H-3 security hardening.

Zero writes are made to the live PostgreSQL database: FastAPI database and
service dependencies are stubbed in memory, and Redis behavior is tested with
a thread-safe in-memory FakeRedis backend implementing the exact sliding-window
Lua script semantics.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import math
import os
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from starlette.requests import Request

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api.v1.endpoints import auth as auth_endpoint
from app.api.v1.endpoints import providers as providers_endpoint
from app.core.client_ip import get_client_ip, parse_trusted_proxy_networks
from app.core.config import Settings, settings
from app.database.session import get_db
from app.main import app
from app.services import rate_limit_service
from app.services.rate_limit_service import (
    SLIDING_WINDOW_LUA,
    RateLimiter,
    RateLimitExceeded,
    RateLimitUnavailableError,
    hash_rate_limit_identifier,
    rate_limiter,
)


# ---------------------------------------------------------------------------
# Thread-safe FakeRedis emulating SLIDING_WINDOW_LUA atomicity & TTL semantics
# ---------------------------------------------------------------------------


class FakeRedisBackend:
    def __init__(self, *, time_fn=None):
        self._lock = threading.Lock()
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, float] = {}
        self.expire_calls: list[tuple[str, int]] = []
        self.zadd_calls: list[tuple[str, str, float]] = []
        self.eval_count = 0
        self.ping_count = 0
        self.fail_ping: Exception | None = None
        self.fail_eval: Exception | None = None
        self._time_fn = time_fn

    def execute_sliding_window(self, key: str, now: float, window: float, limit: int, member: str):
        with self._lock:
            self.eval_count += 1
            if self.fail_eval is not None:
                raise self.fail_eval

            bucket = self.zsets.setdefault(key, {})
            cutoff = now - window
            expired_members = [m for m, score in bucket.items() if score <= cutoff]
            for m in expired_members:
                del bucket[m]

            if len(bucket) >= limit:
                oldest_score = min(bucket.values()) if bucket else now
                remaining = math.ceil(window - (now - oldest_score))
                retry_after = remaining if remaining > 0 else 1
                # MUST NOT call ZADD or EXPIRE on rejection
                return [0, retry_after]

            bucket[member] = now
            self.zadd_calls.append((key, member, now))
            ttl = max(math.ceil(window), 1)
            self.ttls[key] = now + ttl
            self.expire_calls.append((key, ttl))
            return [1, 0]


class FakeRedisClient:
    def __init__(self, backend: FakeRedisBackend):
        self.backend = backend

    def ping(self) -> bool:
        self.backend.ping_count += 1
        if self.backend.fail_ping is not None:
            raise self.backend.fail_ping
        return True

    def register_script(self, script_source: str):
        assert "ZREMRANGEBYSCORE" in script_source
        assert "ZCARD" in script_source

        def _run(keys, args):
            key = keys[0]
            now, window, limit, member = float(args[0]), float(args[1]), int(args[2]), str(args[3])
            return self.backend.execute_sliding_window(key, now, window, limit, member)

        return _run


def _make_request(peer_host: str | None, xff_headers: list[str] | None = None) -> Request:
    raw_headers = []
    for value in xff_headers or []:
        raw_headers.append((b"x-forwarded-for", value.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": raw_headers,
        "client": (peer_host, 54321) if peer_host is not None else None,
    }
    return Request(scope)


def _dummy_db():
    yield MagicMock()


@pytest.fixture
def isolated_client(monkeypatch):
    rate_limiter.reset_state()
    monkeypatch.setattr(settings, "redis_url", None)
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "")

    app.dependency_overrides[get_db] = _dummy_db
    try:
        with TestClient(app, client=("198.51.100.10", 50000)) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        rate_limiter.reset_state()


def _fake_profile(email: str):
    return {
        "id": "00000000-0000-0000-0000-000000000001",
        "name": "Test User",
        "first_name": "Test",
        "last_name": "User",
        "email": email,
        "role": "end_user",
        "role_key": "end_user",
        "roles": ["end_user"],
        "permissions": [],
        "is_active": True,
        "is_suspended": False,
        "is_verified": True,
    }


# ---------------------------------------------------------------------------
# H-2: Trusted Client IP Extraction Tests
# ---------------------------------------------------------------------------


def test_trusted_proxy_cidrs_validation():
    assert parse_trusted_proxy_networks("") == ()
    nets = parse_trusted_proxy_networks("127.0.0.1, 10.0.0.0/8, ::1")
    assert len(nets) == 3

    with pytest.raises(ValueError):
        parse_trusted_proxy_networks("127.0.0.1, not-a-cidr")

    with pytest.raises(ValidationError):
        Settings(
            app_name="Test",
            app_env="development",
            debug=True,
            database_url="postgresql+psycopg://u:p@localhost:5432/db",
            jwt_secret_key="x" * 40,
            jwt_algorithm="HS256",
            access_token_expire_minutes=15,
            frontend_url="http://localhost:5173",
            trusted_proxy_cidrs="999.999.999.999/24",
        )


def test_spoofed_xff_ignored_by_default_and_for_untrusted_peers():
    req = _make_request("203.0.113.42", ["1.1.1.1"])
    assert get_client_ip(req, trusted_networks=()) == "203.0.113.42"

    trusted = parse_trusted_proxy_networks("10.0.0.0/8,127.0.0.1")
    assert get_client_ip(req, trusted_networks=trusted) == "203.0.113.42"


def test_trusted_proxy_parses_single_and_multihop_xff_right_to_left():
    trusted = parse_trusted_proxy_networks("10.0.0.0/8,127.0.0.1")

    single = _make_request("127.0.0.1", ["6.6.6.6, 198.51.100.7"])
    assert get_client_ip(single, trusted_networks=trusted) == "198.51.100.7"

    multihop = _make_request("10.0.0.1", ["6.6.6.6, 198.51.100.7, 10.0.0.2"])
    assert get_client_ip(multihop, trusted_networks=trusted) == "198.51.100.7"

    multi_header = _make_request("10.0.0.1", ["6.6.6.6, 198.51.100.7", "10.0.0.3"])
    assert get_client_ip(multi_header, trusted_networks=trusted) == "198.51.100.7"


def test_malformed_xff_and_missing_client_handled_safely():
    trusted = parse_trusted_proxy_networks("10.0.0.0/8")

    # Malformed token blocks traversal to attacker's spoofed leftmost IP
    malformed_right = _make_request("10.0.0.1", ["1.2.3.4, garbage"])
    assert get_client_ip(malformed_right, trusted_networks=trusted) == "10.0.0.1"

    malformed_mid = _make_request("10.0.0.1", ["1.2.3.4, not-an-ip, 10.0.0.2"])
    assert get_client_ip(malformed_mid, trusted_networks=trusted) == "10.0.0.2"

    # IPv4-mapped IPv6 peer matches IPv4 trusted CIDR
    mapped = _make_request("::ffff:10.0.0.5", ["198.51.100.8"])
    assert get_client_ip(mapped, trusted_networks=trusted) == "198.51.100.8"

    # Missing client metadata
    assert get_client_ip(_make_request(None), trusted_networks=trusted) == "unknown"


# ---------------------------------------------------------------------------
# H-3: Redis Sliding-Window, Recovery, Concurrency & Fail-Closed Tests
# ---------------------------------------------------------------------------


def test_lua_script_checks_before_recording():
    zcard_pos = SLIDING_WINDOW_LUA.index("ZCARD")
    limit_check_pos = SLIDING_WINDOW_LUA.index("if current >= limit then")
    zadd_pos = SLIDING_WINDOW_LUA.index("ZADD")
    assert zcard_pos < limit_check_pos < zadd_pos


def test_redis_rejected_requests_do_not_extend_window(monkeypatch):
    fake_now = [1000.0]
    monkeypatch.setattr(rate_limit_service.time, "time", lambda: fake_now[0])
    monkeypatch.setattr(settings, "redis_url", "redis://fake-local:6379/0")
    monkeypatch.setattr(settings, "app_env", "production")

    backend = FakeRedisBackend()
    limiter = RateLimiter(redis_factory=lambda url: FakeRedisClient(backend))

    limiter.check("k1", max_requests=2, window_seconds=60)
    fake_now[0] = 1010.0
    limiter.check("k1", max_requests=2, window_seconds=60)
    assert len(backend.zadd_calls) == 2
    assert len(backend.expire_calls) == 2
    ttl_before_reject = backend.ttls["rl:k1"]

    # Burst of rejected requests MUST NOT add entries or extend EXPIRE
    fake_now[0] = 1030.0
    for _ in range(5):
        with pytest.raises(RateLimitExceeded) as exc_info:
            limiter.check("k1", max_requests=2, window_seconds=60)
        assert exc_info.value.retry_after_seconds == 30

    assert len(backend.zadd_calls) == 2
    assert len(backend.expire_calls) == 2
    assert backend.ttls["rl:k1"] == ttl_before_reject

    # Window slides cleanly once oldest entry expires (1000 + 60 = 1060)
    fake_now[0] = 1060.0
    limiter.check("k1", max_requests=2, window_seconds=60)
    assert len(backend.zadd_calls) == 3


def test_redis_atomic_concurrency_and_multi_worker_shared_limits(monkeypatch):
    monkeypatch.setattr(settings, "redis_url", "redis://fake-local:6379/0")
    monkeypatch.setattr(settings, "app_env", "production")

    shared_backend = FakeRedisBackend()
    worker_a = RateLimiter(redis_factory=lambda url: FakeRedisClient(shared_backend))
    worker_b = RateLimiter(redis_factory=lambda url: FakeRedisClient(shared_backend))

    def _attempt(idx: int) -> bool:
        limiter = worker_a if idx % 2 == 0 else worker_b
        try:
            limiter.check("shared-key", max_requests=5, window_seconds=60)
            return True
        except RateLimitExceeded:
            return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(_attempt, range(30)))

    assert sum(results) == 5
    assert results.count(False) == 25


def test_redis_connection_recovery_with_cooldown(monkeypatch):
    fake_mono = [100.0]
    monkeypatch.setattr(rate_limit_service.time, "monotonic", lambda: fake_mono[0])
    monkeypatch.setattr(settings, "redis_url", "redis://fake-local:6379/0")
    monkeypatch.setattr(settings, "redis_retry_cooldown_seconds", 30)
    monkeypatch.setattr(settings, "app_env", "development")

    backend = FakeRedisBackend()
    backend.fail_ping = ConnectionError("sensitive-host-detail-should-not-leak")
    limiter = RateLimiter(redis_factory=lambda url: FakeRedisClient(backend))

    # First call fails ping and falls back to memory in dev
    limiter.check("rec", max_requests=10, window_seconds=60)
    assert backend.ping_count == 1

    # During cooldown, Redis is NOT hammered
    fake_mono[0] = 115.0
    limiter.check("rec", max_requests=10, window_seconds=60)
    assert backend.ping_count == 1

    # Redis comes back online; after cooldown elapses, limiter reconnects automatically
    backend.fail_ping = None
    fake_mono[0] = 131.0
    limiter.check("rec", max_requests=10, window_seconds=60)
    assert backend.ping_count == 2
    assert backend.eval_count == 1


def test_production_fails_closed_without_leaking_redis_errors(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "redis_url", None)

    limiter = RateLimiter()
    with pytest.raises(RateLimitUnavailableError) as exc_info:
        limiter.check("prod-no-redis", max_requests=5, window_seconds=60)
    assert "redis" not in str(exc_info.value).lower()

    # Runtime error mid-check also fails closed cleanly
    monkeypatch.setattr(settings, "redis_url", "redis://fake-local:6379/0")
    backend = FakeRedisBackend()
    backend.fail_eval = RuntimeError("internal-password-leak-xyz")
    limiter_err = RateLimiter(redis_factory=lambda url: FakeRedisClient(backend))

    with pytest.raises(RateLimitUnavailableError) as exc_info2:
        limiter_err.check("prod-err", max_requests=5, window_seconds=60)
    assert "internal-password-leak-xyz" not in str(exc_info2.value)


def test_hash_rate_limit_identifier_normalizes_and_hides_raw_value():
    h1 = hash_rate_limit_identifier("Victim@Example.COM")
    h2 = hash_rate_limit_identifier("  victim@example.com  ")
    assert h1 == h2
    assert len(h1) == 64
    assert "victim" not in h1
    assert "@" not in h1


# ---------------------------------------------------------------------------
# H-1: Auth & OTP Endpoint Rate Limiting Integration Tests (No DB Writes)
# ---------------------------------------------------------------------------


def test_login_rate_limits_ip_and_email_and_hides_raw_email(isolated_client, monkeypatch):
    raw_email = "Victim.User@Example.COM"
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "198.51.100.10/32")
    monkeypatch.setattr(settings, "login_email_rate_limit", 2)
    monkeypatch.setattr(settings, "login_ip_rate_limit", 3)
    monkeypatch.setattr(
        auth_endpoint,
        "login_user",
        lambda db, email, password, remember_me: (_ for _ in ()).throw(
            ValueError("Invalid email or password")
        ),
    )

    # 2 attempts from different forwarded IPs hit email limit (case/whitespace normalized)
    r1 = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": raw_email, "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "203.0.113.1"},
    )
    r2 = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": "  victim.user@example.com  ", "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "203.0.113.2"},
    )
    assert r1.status_code == 401
    assert r2.status_code == 401

    r3 = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": "victim.user@example.com", "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "203.0.113.3"},
    )
    assert r3.status_code == 429
    assert int(r3.headers["retry-after"]) >= 1
    assert r3.headers["x-error-code"] == "rate_limit_exceeded"

    # Raw email must never appear in rate-limit storage keys
    assert all("victim" not in k and "@" not in k for k in rate_limiter._memory_buckets)

    # IP limit triggers across distinct emails
    for i in range(3):
        res = isolated_client.post(
            "/api/v1/auth/login",
            json={"email": f"spray{i}@example.com", "password": "wrong-password-123"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert res.status_code == 401

    blocked_ip = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": "spray_final@example.com", "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert blocked_ip.status_code == 429
    assert blocked_ip.headers["x-error-code"] == "rate_limit_exceeded"


def test_login_production_redis_unavailable_returns_503(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "rate_limit_key_pepper", "test-rl-pepper-" + "p" * 24)
    monkeypatch.setattr(settings, "redis_url", None)

    res = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "Password@123"},
    )
    assert res.status_code == 503
    assert res.headers["x-error-code"] == "rate_limiter_unavailable"
    assert "redis" not in res.json()["detail"].lower()


def test_spoofed_xff_cannot_bypass_login_ip_limit(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_cidrs", "")
    monkeypatch.setattr(settings, "login_ip_rate_limit", 2)
    monkeypatch.setattr(
        auth_endpoint,
        "login_user",
        lambda db, email, password, remember_me: (_ for _ in ()).throw(
            ValueError("Invalid email or password")
        ),
    )

    for i in range(2):
        res = isolated_client.post(
            "/api/v1/auth/login",
            json={"email": f"u{i}@example.com", "password": "wrong-password-123"},
            headers={"X-Forwarded-For": f"10.20.30.{i}"},
        )
        assert res.status_code == 401

    blocked = isolated_client.post(
        "/api/v1/auth/login",
        json={"email": "u9@example.com", "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "10.20.30.99"},
    )
    assert blocked.status_code == 429


def test_forgot_password_is_enumeration_safe_and_rate_limited(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "forgot_password_email_rate_limit", 2)
    monkeypatch.setattr(settings, "forgot_password_ip_rate_limit", 10)
    calls: list[str] = []
    monkeypatch.setattr(
        auth_endpoint,
        "request_password_reset",
        lambda db, email: calls.append(email),
    )

    for email in ("existing@example.com", "unknown@example.com"):
        r1 = isolated_client.post("/api/v1/auth/forgot-password", json={"email": email})
        r2 = isolated_client.post("/api/v1/auth/forgot-password", json={"email": email})
        r3 = isolated_client.post("/api/v1/auth/forgot-password", json={"email": email})
        assert r1.status_code == r2.status_code == 200
        assert r1.json() == r2.json()
        assert r3.status_code == 429
        assert int(r3.headers["retry-after"]) >= 1
        assert r3.headers["x-error-code"] == "rate_limit_exceeded"

    assert all("@" not in k for k in rate_limiter._memory_buckets)
    assert len(calls) == 4


def test_reset_password_rate_limited_and_token_not_stored_raw(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "reset_password_token_rate_limit", 2)
    monkeypatch.setattr(settings, "reset_password_ip_rate_limit", 10)
    secret_token = "super-secret-reset-token-value-123456"
    monkeypatch.setattr(
        auth_endpoint,
        "reset_password_with_token",
        lambda db, raw_token, new_password: (_ for _ in ()).throw(
            ValueError("Invalid or expired reset token")
        ),
    )

    for _ in range(2):
        res = isolated_client.post(
            "/api/v1/auth/reset-password",
            json={"token": secret_token, "password": "NewPassword@123", "confirmPassword": "NewPassword@123"},
        )
        assert res.status_code == 400

    blocked = isolated_client.post(
        "/api/v1/auth/reset-password",
        json={"token": secret_token, "password": "NewPassword@123", "confirmPassword": "NewPassword@123"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert all(secret_token not in k for k in rate_limiter._memory_buckets)


def test_refresh_endpoint_rate_limited_but_allows_normal_rotation(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "refresh_ip_rate_limit", 2)
    expires = datetime.now(timezone.utc) + timedelta(days=7)
    monkeypatch.setattr(
        auth_endpoint,
        "rotate_refresh_session",
        lambda db, raw_refresh_token: (
            "fresh-access-jwt",
            "fresh-refresh-token",
            expires,
            _fake_profile("user@example.com"),
        ),
    )

    isolated_client.cookies.set(settings.refresh_cookie_name, "initial-token")
    assert isolated_client.post("/api/v1/auth/refresh").status_code == 200
    assert isolated_client.post("/api/v1/auth/refresh").status_code == 200

    blocked = isolated_client.post("/api/v1/auth/refresh")
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert blocked.headers["x-error-code"] == "rate_limit_exceeded"


def test_existing_otp_endpoints_keep_limits_with_hashed_keys(isolated_client, monkeypatch):
    monkeypatch.setattr(settings, "otp_generate_rate_limit", 2)
    monkeypatch.setattr(settings, "otp_verify_rate_limit", 2)
    monkeypatch.setattr(auth_endpoint, "resend_registration_otp", lambda db, email: None)
    monkeypatch.setattr(auth_endpoint, "verify_registration_email", lambda db, email, otp_code: None)
    monkeypatch.setattr(providers_endpoint, "resend_provider_verification_otp", lambda db, email: None)

    cust_email = "cust.otp@example.com"
    for _ in range(2):
        assert isolated_client.post("/api/v1/auth/resend-verification", json={"email": cust_email}).status_code == 200
    assert isolated_client.post("/api/v1/auth/resend-verification", json={"email": cust_email}).status_code == 429

    for _ in range(2):
        assert isolated_client.post("/api/v1/auth/verify-email", json={"email": cust_email, "otp": "123456"}).status_code == 200
    assert isolated_client.post("/api/v1/auth/verify-email", json={"email": cust_email, "otp": "123456"}).status_code == 429

    prov_email = "prov.otp@example.com"
    for _ in range(2):
        assert isolated_client.post("/api/v1/providers/applications/resend-verification", json={"email": prov_email}).status_code == 200
    assert isolated_client.post("/api/v1/providers/applications/resend-verification", json={"email": prov_email}).status_code == 429

    assert all(cust_email not in k and prov_email not in k for k in rate_limiter._memory_buckets)
