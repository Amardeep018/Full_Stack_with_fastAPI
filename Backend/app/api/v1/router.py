from fastapi import APIRouter

from app.api.v1.endpoints.admin import router as admin_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.bookings import router as bookings_router
from app.api.v1.endpoints.dashboard import router as dashboard_router
from app.api.v1.endpoints.events import router as events_router
from app.api.v1.endpoints.issues import router as issues_router
from app.api.v1.endpoints.media import router as media_router
from app.api.v1.endpoints.notifications import router as notifications_router
from app.api.v1.endpoints.providers import router as providers_router


api_router = APIRouter()

api_router.include_router(auth_router)
api_router.include_router(providers_router)
api_router.include_router(events_router)
api_router.include_router(bookings_router)
api_router.include_router(issues_router)
api_router.include_router(media_router)
api_router.include_router(notifications_router)
api_router.include_router(dashboard_router)
api_router.include_router(admin_router)
