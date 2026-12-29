from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import settings
from app.database.session import engine


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    version="1.0.0",
)


# -----------------------------------------
# CORS Configuration
# -----------------------------------------

allowed_origins = [settings.frontend_url.rstrip("/")]
if not settings.is_production:
    for dev_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        if dev_origin not in allowed_origins:
            allowed_origins.append(dev_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    expose_headers=["X-Error-Code", "Retry-After", "X-Idempotent-Replay"],
)


# -----------------------------------------
# API Routers
# -----------------------------------------

app.include_router(
    api_router,
    prefix="/api/v1",
)


# -----------------------------------------
# Root Endpoint
# -----------------------------------------

@app.get("/")
def root():
    return {
        "message": "Wedding & Social Event Planner API is running",
        "environment": settings.app_env,
        "docs": "/docs",
    }


# -----------------------------------------
# Health Check
# -----------------------------------------

@app.get("/health")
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
        "application": settings.app_name,
    }
