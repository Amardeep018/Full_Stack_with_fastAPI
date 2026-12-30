from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import Settings, settings
from app.core.security_headers import SecurityHeadersMiddleware
from app.database.session import engine


def create_app(app_settings: Settings = settings) -> FastAPI:
    docs_enabled = not app_settings.is_production

    application = FastAPI(
        title=app_settings.app_name,
        debug=False if app_settings.is_production else app_settings.debug,
        version="1.0.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )

    # -----------------------------------------
    # Middleware Order (added inner -> outer)
    # -----------------------------------------

    allowed_origins = [app_settings.frontend_url.rstrip("/")]
    if not app_settings.is_production:
        for dev_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            if dev_origin not in allowed_origins:
                allowed_origins.append(dev_origin)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["X-Error-Code", "Retry-After", "X-Idempotent-Replay"],
    )

    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=app_settings.effective_allowed_hosts,
    )

    application.add_middleware(
        SecurityHeadersMiddleware,
        is_production=app_settings.is_production,
        trusted_proxy_networks=app_settings.trusted_proxy_networks,
    )

    # -----------------------------------------
    # API Routers
    # -----------------------------------------

    application.include_router(
        api_router,
        prefix="/api/v1",
    )

    # -----------------------------------------
    # Root Endpoint
    # -----------------------------------------

    @application.get("/")
    def root():
        return {
            "message": "Wedding & Social Event Planner API is running",
            "environment": app_settings.app_env,
            "docs": "/docs" if docs_enabled else None,
        }

    # -----------------------------------------
    # Health Check
    # -----------------------------------------

    @application.get("/health")
    def health_check():
        db_status = "connected"
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            db_status = "unavailable"

        return {
            "status": "healthy" if db_status == "connected" else "degraded",
            "database": db_status,
            "application": app_settings.app_name,
        }

    return application


app = create_app(settings)
