"""
Isolated unit and API tests for Phase 3 Production Configuration & Security Headers
(audit findings M-1 and M-4).

Zero live database writes and zero modifications to actual .env files.
"""

import os
import sys

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.core.config import Settings
from app.core.security_headers import HSTS_HEADER_VALUE, PERMISSIONS_POLICY_VALUE
from app.main import create_app


def _valid_prod_kwargs(**overrides) -> dict:
    base = {
        "app_name": "WSEGVP Test Prod API",
        "app_env": "production",
        "debug": False,
        "database_url": "postgresql+psycopg://user:pass@db.internal:5432/wsegvp",
        "jwt_secret_key": "j" * 40,
        "jwt_algorithm": "HS256",
        "access_token_expire_minutes": 15,
        "otp_pepper_secret": "o" * 40,
        "rate_limit_key_pepper": "r" * 40,
        "redis_url": "rediss://redis.internal:6380/0",
        "cookie_secure": True,
        "frontend_url": "https://app.example.com",
        "allowed_hosts": "api.example.com,www.example.com",
    }
    base.update(overrides)
    return base


def _valid_dev_kwargs(**overrides) -> dict:
    base = {
        "app_name": "WSEGVP Test Dev API",
        "app_env": "development",
        "debug": True,
        "database_url": "postgresql+psycopg://user:pass@localhost:5432/wsegvp",
        "jwt_secret_key": "d" * 40,
        "jwt_algorithm": "HS256",
        "access_token_expire_minutes": 15,
        "cookie_secure": False,
        "frontend_url": "http://localhost:5173",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Phase 1: Production Environment Configuration Validation
# ---------------------------------------------------------------------------


def test_production_config_valid_succeeds():
    cfg = Settings(_env_file=None, **_valid_prod_kwargs())
    assert cfg.is_production is True
    assert cfg.effective_allowed_hosts == ["api.example.com", "www.example.com"]
    assert cfg.effective_cookie_secure is True
    assert cfg.effective_otp_pepper == "o" * 40
    assert cfg.effective_rate_limit_pepper == "r" * 40


def test_app_env_rejects_unknown_value():
    with pytest.raises(ValidationError, match="APP_ENV"):
        Settings(_env_file=None, **_valid_dev_kwargs(app_env="staging-invalid"))


def test_production_rejects_debug_true():
    with pytest.raises(ValidationError, match="DEBUG must be false"):
        Settings(_env_file=None, **_valid_prod_kwargs(debug=True))


def test_production_rejects_cookie_secure_false():
    with pytest.raises(ValidationError, match="COOKIE_SECURE must be true"):
        Settings(_env_file=None, **_valid_prod_kwargs(cookie_secure=False))


def test_production_rejects_non_https_frontend_url():
    with pytest.raises(ValidationError, match="FRONTEND_URL must be a valid HTTPS URL"):
        Settings(_env_file=None, **_valid_prod_kwargs(frontend_url="http://app.example.com"))

    with pytest.raises(ValidationError, match="FRONTEND_URL must be a valid HTTPS URL"):
        Settings(_env_file=None, **_valid_prod_kwargs(frontend_url="app.example.com"))


def test_production_rejects_missing_or_reused_security_secrets():
    with pytest.raises(ValidationError, match="OTP_PEPPER_SECRET"):
        Settings(_env_file=None, **_valid_prod_kwargs(otp_pepper_secret=None))

    with pytest.raises(ValidationError, match="RATE_LIMIT_KEY_PEPPER"):
        Settings(_env_file=None, **_valid_prod_kwargs(rate_limit_key_pepper=None))

    # Reusing JWT secret for OTP or rate-limit pepper must be rejected without echoing value
    reused = "s" * 40
    with pytest.raises(ValidationError) as exc_info:
        Settings(
            _env_file=None,
            **_valid_prod_kwargs(
                jwt_secret_key=reused,
                otp_pepper_secret=reused,
                rate_limit_key_pepper=reused,
            ),
        )
    error_text = str(exc_info.value)
    assert "OTP_PEPPER_SECRET must be distinct" in error_text
    assert reused not in error_text


def test_production_rejects_missing_or_invalid_redis_url():
    with pytest.raises(ValidationError, match="REDIS_URL"):
        Settings(_env_file=None, **_valid_prod_kwargs(redis_url=None))

    with pytest.raises(ValidationError, match="REDIS_URL"):
        Settings(_env_file=None, **_valid_prod_kwargs(redis_url="http://redis.internal:6379"))


def test_production_rejects_missing_or_wildcard_allowed_hosts():
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS must be explicitly configured"):
        Settings(_env_file=None, **_valid_prod_kwargs(allowed_hosts=""))

    with pytest.raises(ValidationError, match="must not contain wildcards"):
        Settings(_env_file=None, **_valid_prod_kwargs(allowed_hosts="*"))

    with pytest.raises(ValidationError, match="must not contain wildcards"):
        Settings(_env_file=None, **_valid_prod_kwargs(allowed_hosts="*.example.com"))


def test_development_configuration_remains_functional():
    cfg = Settings(_env_file=None, **_valid_dev_kwargs())
    assert cfg.is_production is False
    assert "localhost" in cfg.effective_allowed_hosts
    assert "127.0.0.1" in cfg.effective_allowed_hosts
    assert cfg.effective_cookie_secure is False
    assert cfg.effective_otp_pepper.startswith("wsegvp-otp-pepper::")
    assert cfg.effective_rate_limit_pepper.startswith("wsegvp-rl-pepper::")


# ---------------------------------------------------------------------------
# Phase 3, 4, 5: TrustedHost, Security Headers, HSTS, OpenAPI Docs
# ---------------------------------------------------------------------------


def test_trusted_host_middleware_accepts_and_rejects_hosts():
    prod_cfg = Settings(_env_file=None, **_valid_prod_kwargs())
    prod_app = create_app(prod_cfg)

    with TestClient(prod_app, base_url="https://api.example.com") as client:
        ok = client.get("/")
        assert ok.status_code == 200

        bad = client.get("/", headers={"Host": "evil.attacker.example"})
        assert bad.status_code == 400
        # Security headers MUST appear even on TrustedHost 400 rejections
        assert bad.headers["x-content-type-options"] == "nosniff"
        assert bad.headers["x-frame-options"] == "DENY"
        assert bad.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert bad.headers["permissions-policy"] == PERMISSIONS_POLICY_VALUE
        assert bad.headers["strict-transport-security"] == HSTS_HEADER_VALUE


def test_security_headers_on_success_error_and_hsts_only_prod_https():
    # Production over HTTPS -> HSTS MUST be present
    prod_cfg = Settings(
        _env_file=None,
        **_valid_prod_kwargs(trusted_proxy_cidrs="10.0.0.1/32"),
    )
    prod_app = create_app(prod_cfg)

    with TestClient(prod_app, base_url="https://api.example.com") as https_client:
        res_ok = https_client.get("/")
        assert res_ok.status_code == 200
        assert res_ok.headers["x-content-type-options"] == "nosniff"
        assert res_ok.headers["x-frame-options"] == "DENY"
        assert res_ok.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert res_ok.headers["permissions-policy"] == PERMISSIONS_POLICY_VALUE
        assert res_ok.headers["strict-transport-security"] == HSTS_HEADER_VALUE

        res_404 = https_client.get("/does-not-exist")
        assert res_404.status_code == 404
        assert res_404.headers["x-content-type-options"] == "nosniff"
        assert res_404.headers["x-frame-options"] == "DENY"
        assert res_404.headers["strict-transport-security"] == HSTS_HEADER_VALUE

    # Production over plain HTTP without trusted proxy HTTPS -> NO HSTS
    with TestClient(prod_app, base_url="http://api.example.com", client=("198.51.100.5", 5000)) as http_client:
        res_spoof = http_client.get("/", headers={"X-Forwarded-Proto": "https"})
        assert res_spoof.status_code == 200
        assert "strict-transport-security" not in res_spoof.headers

    # Production over HTTP from trusted proxy with X-Forwarded-Proto: https -> HSTS emitted
    with TestClient(prod_app, base_url="http://api.example.com", client=("10.0.0.1", 5000)) as proxy_client:
        res_proxy = proxy_client.get("/", headers={"X-Forwarded-Proto": "https"})
        assert res_proxy.status_code == 200
        assert res_proxy.headers["strict-transport-security"] == HSTS_HEADER_VALUE

    # Development over HTTP -> baseline headers present, NO HSTS
    dev_cfg = Settings(_env_file=None, **_valid_dev_kwargs())
    dev_app = create_app(dev_cfg)
    with TestClient(dev_app, base_url="http://localhost:8000") as dev_client:
        res_dev = dev_client.get("/")
        assert res_dev.status_code == 200
        assert res_dev.headers["x-content-type-options"] == "nosniff"
        assert res_dev.headers["x-frame-options"] == "DENY"
        assert res_dev.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert res_dev.headers["permissions-policy"] == PERMISSIONS_POLICY_VALUE
        assert "strict-transport-security" not in res_dev.headers


def test_cors_still_works_with_security_headers():
    dev_cfg = Settings(_env_file=None, **_valid_dev_kwargs())
    dev_app = create_app(dev_cfg)

    with TestClient(dev_app, base_url="http://localhost:8000") as client:
        preflight = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,Idempotency-Key",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert preflight.headers.get("x-content-type-options") == "nosniff"


def test_openapi_docs_disabled_in_production_and_enabled_in_development():
    prod_cfg = Settings(_env_file=None, **_valid_prod_kwargs())
    prod_app = create_app(prod_cfg)
    with TestClient(prod_app, base_url="https://api.example.com") as prod_client:
        assert prod_client.get("/").json()["docs"] is None
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404
        assert prod_app.openapi_url is None

    dev_cfg = Settings(_env_file=None, **_valid_dev_kwargs())
    dev_app = create_app(dev_cfg)
    with TestClient(dev_app, base_url="http://localhost:8000") as dev_client:
        assert dev_client.get("/").json()["docs"] == "/docs"
        assert dev_client.get("/docs").status_code == 200
        assert dev_client.get("/redoc").status_code == 200
        assert dev_client.get("/openapi.json").status_code == 200
