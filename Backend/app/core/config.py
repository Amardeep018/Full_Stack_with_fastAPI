import re
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.client_ip import parse_trusted_proxy_networks

ALLOWED_ENVIRONMENTS = frozenset({"development", "production"})
_MIN_SECRET_LENGTH = 32
_DEV_DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "testserver")
_SAFE_HOST_RE = re.compile(r"^(\*\.)?[a-z0-9.\[\]:-]+$")


def parse_allowed_hosts(raw_hosts: str) -> tuple[str, ...]:
    if not raw_hosts or not raw_hosts.strip():
        return ()
    hosts: list[str] = []
    seen: set[str] = set()
    for entry in raw_hosts.split(","):
        host = entry.strip().lower()
        if not host:
            continue
        if "://" in host or "/" in host or any(ch.isspace() for ch in host):
            raise ValueError(f"Invalid host entry in ALLOWED_HOSTS: {host!r}")
        if not _SAFE_HOST_RE.fullmatch(host) and host != "*":
            raise ValueError(f"Invalid host entry in ALLOWED_HOSTS: {host!r}")
        if host not in seen:
            seen.add(host)
            hosts.append(host)
    return tuple(hosts)


class Settings(BaseSettings):

    # Application Configuration
    app_name: str
    app_env: str
    debug: bool

    # Database Configuration
    database_url: str = Field(min_length=1)

    # JWT Authentication Configuration
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str
    access_token_expire_minutes: int = Field(gt=0)

    # Refresh & Password Reset Token Configuration
    refresh_token_expire_days: int = Field(default=7, gt=0)
    refresh_token_remember_days: int = Field(default=30, gt=0)
    password_reset_expire_minutes: int = Field(default=30, gt=0)

    # OTP Security Configuration
    otp_pepper_secret: str | None = None
    otp_expire_minutes: int = Field(default=5, gt=0)
    otp_max_attempts: int = Field(default=5, gt=0)
    otp_resend_cooldown_seconds: int = Field(default=60, ge=0)
    otp_rate_limit_window_seconds: int = Field(default=900, gt=0)
    otp_generate_rate_limit: int = Field(default=5, gt=0)
    otp_verify_rate_limit: int = Field(default=15, gt=0)

    # Redis Configuration (required in production for distributed rate limiting)
    redis_url: str | None = None
    redis_retry_cooldown_seconds: int = Field(default=30, gt=0)
    redis_socket_timeout_seconds: float = Field(default=1.5, gt=0)
    rate_limit_key_pepper: str | None = None

    # Trusted Reverse Proxy Configuration (empty by default: never trust X-Forwarded-For)
    trusted_proxy_cidrs: str = ""

    # Trusted Host Configuration (comma-separated hostnames; required without wildcards in production)
    allowed_hosts: str = ""

    # Authentication Rate Limiting Configuration
    auth_rate_limit_window_seconds: int = Field(default=900, gt=0)
    login_ip_rate_limit: int = Field(default=20, gt=0)
    login_email_rate_limit: int = Field(default=10, gt=0)
    forgot_password_ip_rate_limit: int = Field(default=10, gt=0)
    forgot_password_email_rate_limit: int = Field(default=5, gt=0)
    reset_password_ip_rate_limit: int = Field(default=15, gt=0)
    reset_password_token_rate_limit: int = Field(default=10, gt=0)
    refresh_ip_rate_limit: int = Field(default=60, gt=0)

    # Cookie Configuration
    refresh_cookie_name: str = "wsegvp_refresh_token"
    cookie_samesite: str = "lax"
    cookie_secure: bool = False
    cookie_domain: str | None = None

    # Frontend Configuration
    frontend_url: str

    # Optional SMTP Email Configuration (for OTP, password reset & notifications)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True

    # Optional Cloudinary Media Storage Configuration
    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: str | None = None
    cloudinary_api_secret: str | None = None
    max_upload_size_mb: int = Field(default=10, gt=0)

    # Optional Bootstrap Admin (used only by seed script when both are set)
    admin_email: str | None = None
    admin_password: str | None = None
    admin_first_name: str = "Super"
    admin_last_name: str = "Admin"

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ALLOWED_ENVIRONMENTS:
            raise ValueError(
                f"APP_ENV must be one of: {', '.join(sorted(ALLOWED_ENVIRONMENTS))}."
            )
        return normalized

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def validate_trusted_proxy_cidrs(cls, value: str) -> str:
        parse_trusted_proxy_networks(value)
        return value

    @field_validator("allowed_hosts")
    @classmethod
    def validate_allowed_hosts(cls, value: str) -> str:
        parse_allowed_hosts(value)
        return value

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        if not self.is_production:
            return self

        errors: list[str] = []

        if self.debug:
            errors.append("DEBUG must be false in production.")

        if not self.cookie_secure:
            errors.append("COOKIE_SECURE must be true in production.")

        parsed_frontend = urlparse(self.frontend_url.strip())
        if parsed_frontend.scheme.lower() != "https" or not parsed_frontend.netloc:
            errors.append("FRONTEND_URL must be a valid HTTPS URL in production.")

        jwt_secret = self.jwt_secret_key.strip()
        otp_pepper = (self.otp_pepper_secret or "").strip()
        rl_pepper = (self.rate_limit_key_pepper or "").strip()

        if len(otp_pepper) < _MIN_SECRET_LENGTH:
            errors.append(
                f"OTP_PEPPER_SECRET must be set and at least {_MIN_SECRET_LENGTH} characters in production."
            )
        elif otp_pepper == jwt_secret:
            errors.append(
                "OTP_PEPPER_SECRET must be distinct from JWT_SECRET_KEY in production."
            )

        if len(rl_pepper) < _MIN_SECRET_LENGTH:
            errors.append(
                f"RATE_LIMIT_KEY_PEPPER must be set and at least {_MIN_SECRET_LENGTH} characters in production."
            )
        elif rl_pepper == jwt_secret or (otp_pepper and rl_pepper == otp_pepper):
            errors.append(
                "RATE_LIMIT_KEY_PEPPER must be distinct from JWT_SECRET_KEY and OTP_PEPPER_SECRET in production."
            )

        redis_url = (self.redis_url or "").strip()
        parsed_redis = urlparse(redis_url) if redis_url else None
        if (
            not parsed_redis
            or parsed_redis.scheme.lower() not in {"redis", "rediss"}
            or not parsed_redis.netloc
        ):
            errors.append(
                "REDIS_URL must be configured with a valid redis:// or rediss:// URL in production."
            )

        hosts = parse_allowed_hosts(self.allowed_hosts)
        if not hosts:
            errors.append("ALLOWED_HOSTS must be explicitly configured in production.")
        elif any("*" in host for host in hosts):
            errors.append("ALLOWED_HOSTS must not contain wildcards in production.")

        if errors:
            raise ValueError("Invalid production configuration: " + " ".join(errors))

        return self

    @property
    def trusted_proxy_networks(self):
        return parse_trusted_proxy_networks(self.trusted_proxy_cidrs)

    @property
    def effective_allowed_hosts(self) -> list[str]:
        hosts = parse_allowed_hosts(self.allowed_hosts)
        if hosts:
            return list(hosts)
        if self.is_production:
            raise RuntimeError("ALLOWED_HOSTS must be configured in production.")
        return list(_DEV_DEFAULT_ALLOWED_HOSTS)

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def effective_cookie_secure(self) -> bool:
        return True if self.is_production else self.cookie_secure

    @property
    def effective_otp_pepper(self) -> str:
        if self.otp_pepper_secret and self.otp_pepper_secret.strip():
            return self.otp_pepper_secret.strip()
        if self.is_production:
            raise RuntimeError("OTP_PEPPER_SECRET must be configured in production.")
        return f"wsegvp-otp-pepper::{self.jwt_secret_key}"

    @property
    def effective_rate_limit_pepper(self) -> str:
        if self.rate_limit_key_pepper and self.rate_limit_key_pepper.strip():
            return self.rate_limit_key_pepper.strip()
        if self.is_production:
            raise RuntimeError(
                "RATE_LIMIT_KEY_PEPPER must be configured in production."
            )
        return f"wsegvp-rl-pepper::{self.effective_otp_pepper}"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
