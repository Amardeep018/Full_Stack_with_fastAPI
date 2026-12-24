from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # Redis Configuration (recommended in production for distributed rate limiting)
    redis_url: str | None = None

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

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def effective_cookie_secure(self) -> bool:
        return True if self.is_production else self.cookie_secure

    @property
    def effective_otp_pepper(self) -> str:
        # Use dedicated OTP_PEPPER_SECRET when set; fall back cleanly to namespaced JWT secret
        return self.otp_pepper_secret or f"wsegvp-otp-pepper::{self.jwt_secret_key}"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
