# System role names (match seeded rows in roles table)
ROLE_END_USER = "end_user"
ROLE_SERVICE_PROVIDER = "service_provider"
ROLE_MODERATOR = "moderator"
ROLE_SUPER_ADMIN = "super_admin"

ROLE_PRIORITY = (
    ROLE_SUPER_ADMIN,
    ROLE_MODERATOR,
    ROLE_SERVICE_PROVIDER,
    ROLE_END_USER,
)

# Display names matching Frontend DashboardPage / DashboardSidebar
ROLE_DISPLAY_NAMES = {
    ROLE_END_USER: "End User",
    ROLE_SERVICE_PROVIDER: "Service Provider",
    ROLE_MODERATOR: "Moderator",
    ROLE_SUPER_ADMIN: "Super Admin",
}

# Service categories matching Frontend ProviderRegisterPage.jsx
SERVICE_CATEGORIES = (
    "Venue",
    "Catering",
    "Photography",
    "Decoration",
    "Entertainment",
    "Other",
)

# Workflow statuses
APPLICATION_STATUSES = ("pending", "approved", "rejected")
EVENT_STATUSES = ("planning", "confirmed", "completed", "cancelled")
BOOKING_STATUSES = (
    "pending",
    "confirmed",
    "in_progress",
    "completed",
    "cancelled",
)
BOOKING_STATUS_LABELS = {
    "pending": "REQUESTED",
    "confirmed": "CONFIRMED",
    "in_progress": "IN_PROGRESS",
    "completed": "COMPLETED",
    "cancelled": "CANCELLED",
}
ISSUE_STATUSES = ("open", "investigating", "resolved", "dismissed")

# OTP verification purposes
OTP_PURPOSE_REGISTRATION_EMAIL = "registration_email_verification"
OTP_PURPOSE_PROVIDER_EMAIL = "provider_email_verification"
OTP_PURPOSES = (
    OTP_PURPOSE_REGISTRATION_EMAIL,
    OTP_PURPOSE_PROVIDER_EMAIL,
)

BOOKING_EARLY_START_MINUTES = 15

ALLOWED_BOOKING_TRANSITIONS = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"in_progress", "cancelled"},
    "in_progress": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

# Default permission definitions
DEFAULT_PERMISSIONS = [
    ("event:manage_own", "Create, update, and delete own events."),
    ("booking:create", "Create event booking requests."),
    ("booking:view_own", "View own bookings."),
    ("booking:manage_provider", "Accept, complete, or cancel provider bookings."),
    ("booking:manage_all", "View and manage all platform bookings."),
    ("service:manage_own", "Create, update, and delete own services."),
    ("provider:apply", "Submit a service provider application."),
    ("provider:verify", "Review, approve, or reject provider applications."),
    ("user:manage", "View and moderate user accounts."),
    ("issue:manage", "Review and resolve reported issues."),
    ("dashboard:view", "View role-specific dashboard analytics."),
    ("platform:admin", "Full platform administration access."),
]

ROLE_PERMISSION_MAP = {
    ROLE_END_USER: [
        "event:manage_own",
        "booking:create",
        "booking:view_own",
        "provider:apply",
        "dashboard:view",
    ],
    ROLE_SERVICE_PROVIDER: [
        "event:manage_own",
        "booking:create",
        "booking:view_own",
        "booking:manage_provider",
        "service:manage_own",
        "dashboard:view",
    ],
    ROLE_MODERATOR: [
        "booking:manage_all",
        "provider:verify",
        "user:manage",
        "issue:manage",
        "dashboard:view",
    ],
    ROLE_SUPER_ADMIN: [name for name, _ in DEFAULT_PERMISSIONS],
}
