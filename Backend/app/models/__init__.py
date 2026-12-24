# Authentication database models
from app.models.user import User
from app.models.role import Role
from app.models.permission import Permission

# Authentication session and password reset models
from app.models.refresh_session import RefreshSession
from app.models.password_reset_token import PasswordResetToken
from app.models.otp_challenge import OtpChallenge

# Many-to-many association tables
from app.models.associations import (
    user_roles,
    role_permissions,
)

# Platform models
from app.models.provider_application import ProviderApplication
from app.models.vendor_profile import VendorProfile
from app.models.service import Service
from app.models.event import Event
from app.models.booking import Booking
from app.models.saved_vendor import SavedVendor
from app.models.review import Review
from app.models.reported_issue import ReportedIssue
from app.models.notification import Notification
from app.models.activity_log import ActivityLog


__all__ = [
    "User",
    "Role",
    "Permission",
    "RefreshSession",
    "PasswordResetToken",
    "OtpChallenge",
    "user_roles",
    "role_permissions",
    "ProviderApplication",
    "VendorProfile",
    "Service",
    "Event",
    "Booking",
    "SavedVendor",
    "Review",
    "ReportedIssue",
    "Notification",
    "ActivityLog",
]
