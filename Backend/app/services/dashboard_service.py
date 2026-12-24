from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_primary_role_key,
    get_role_display_name,
    get_user_role_names,
)
from app.core.constants import (
    ROLE_END_USER,
    ROLE_MODERATOR,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
)
from app.models.activity_log import ActivityLog
from app.models.booking import Booking
from app.models.event import Event
from app.models.provider_application import ProviderApplication
from app.models.reported_issue import ReportedIssue
from app.models.saved_vendor import SavedVendor
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.schemas.dashboard import (
    BookingStatusPoint,
    DashboardActivityItem,
    DashboardChartsResponse,
    DashboardOverviewResponse,
    DashboardSearchItem,
    DashboardSearchResponse,
    DashboardStatItem,
    MonthlyBookingPoint,
)
from app.services.activity_service import format_relative_time


def _format_inr(amount: float) -> str:
    """Format INR values cleanly (e.g. ₹1,24,500 or ₹12.5L)."""
    if amount >= 10000000:
        return f"₹{amount / 10000000:.2f}Cr"
    if amount >= 100000:
        return f"₹{amount / 100000:.1f}L"
    integer = int(round(amount))
    s = str(abs(integer))
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted = ",".join(groups) + "," + last3
    else:
        formatted = s
    return f"-₹{formatted}" if integer < 0 else f"₹{formatted}"


def _month_bounds(now: datetime, months_back: int = 0) -> tuple[datetime, datetime]:
    year = now.year
    month = now.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


def _percent_change(current: float, previous: float) -> tuple[str, str]:
    if previous == 0:
        if current == 0:
            return "0%", "up"
        return "+100%", "up"
    pct = ((current - previous) / previous) * 100.0
    trend = "up" if pct >= 0 else "down"
    sign = "+" if pct >= 0 else ""
    return f"{sign}{round(pct)}%", trend


def _count_in_window(db: Session, model, col, start: datetime, end: datetime, *extra) -> int:
    return int(
        db.scalar(
            select(func.count(model.id)).where(
                col >= start,
                col < end,
                *extra,
            )
        )
        or 0
    )


def _sum_in_window(db: Session, model, sum_col, date_col, start: datetime, end: datetime, *extra) -> float:
    val = db.scalar(
        select(func.coalesce(func.sum(sum_col), 0)).where(
            date_col >= start,
            date_col < end,
            *extra,
        )
    )
    return float(val or 0)


def get_dashboard_stats(
    db: Session,
    user: User,
    role_key: str,
) -> tuple[str, str, list[DashboardStatItem]]:
    now = datetime.now(timezone.utc)
    cur_start, cur_end = _month_bounds(now, 0)
    prev_start, prev_end = _month_bounds(now, 1)

    if role_key == ROLE_SUPER_ADMIN:
        total_users = int(db.scalar(select(func.count(User.id))) or 0)
        u_cur = _count_in_window(db, User, User.created_at, cur_start, cur_end)
        u_prev = _count_in_window(db, User, User.created_at, prev_start, prev_end)
        u_change, u_trend = _percent_change(u_cur, u_prev)

        total_providers = int(
            db.scalar(
                select(func.count(VendorProfile.id)).where(
                    VendorProfile.is_active.is_(True)
                )
            )
            or 0
        )
        p_cur = _count_in_window(db, VendorProfile, VendorProfile.created_at, cur_start, cur_end)
        p_prev = _count_in_window(db, VendorProfile, VendorProfile.created_at, prev_start, prev_end)
        p_change, p_trend = _percent_change(p_cur, p_prev)

        total_bookings = int(db.scalar(select(func.count(Booking.id))) or 0)
        b_cur = _count_in_window(db, Booking, Booking.created_at, cur_start, cur_end)
        b_prev = _count_in_window(db, Booking, Booking.created_at, prev_start, prev_end)
        b_change, b_trend = _percent_change(b_cur, b_prev)

        revenue = float(
            db.scalar(
                select(func.coalesce(func.sum(Booking.amount), 0)).where(
                    Booking.status.in_(["confirmed", "completed"])
                )
            )
            or 0
        )
        r_cur = _sum_in_window(
            db, Booking, Booking.amount, Booking.created_at, cur_start, cur_end,
            Booking.status.in_(["confirmed", "completed"]),
        )
        r_prev = _sum_in_window(
            db, Booking, Booking.amount, Booking.created_at, prev_start, prev_end,
            Booking.status.in_(["confirmed", "completed"]),
        )
        r_change, r_trend = _percent_change(r_cur, r_prev)

        return (
            "Platform Overview",
            "Monitor overall platform performance and operations.",
            [
                DashboardStatItem(
                    key="total_users",
                    title="Total Users",
                    value=f"{total_users:,}",
                    raw_value=float(total_users),
                    change=u_change,
                    description="compared to last month",
                    trend=u_trend,
                ),
                DashboardStatItem(
                    key="total_providers",
                    title="Total Providers",
                    value=f"{total_providers:,}",
                    raw_value=float(total_providers),
                    change=p_change,
                    description="compared to last month",
                    trend=p_trend,
                ),
                DashboardStatItem(
                    key="total_bookings",
                    title="Total Bookings",
                    value=f"{total_bookings:,}",
                    raw_value=float(total_bookings),
                    change=b_change,
                    description="compared to last month",
                    trend=b_trend,
                ),
                DashboardStatItem(
                    key="platform_revenue",
                    title="Platform Revenue",
                    value=_format_inr(revenue),
                    raw_value=revenue,
                    change=r_change,
                    description="compared to last month",
                    trend=r_trend,
                ),
            ],
        )

    if role_key == ROLE_MODERATOR:
        total_users = int(db.scalar(select(func.count(User.id))) or 0)
        u_cur = _count_in_window(db, User, User.created_at, cur_start, cur_end)
        u_prev = _count_in_window(db, User, User.created_at, prev_start, prev_end)
        u_change, u_trend = _percent_change(u_cur, u_prev)

        pending_verifications = int(
            db.scalar(
                select(func.count(ProviderApplication.id)).where(
                    ProviderApplication.status == "pending"
                )
            )
            or 0
        )
        pv_new = _count_in_window(
            db, ProviderApplication, ProviderApplication.created_at, cur_start, cur_end,
            ProviderApplication.status == "pending",
        )

        reported_issues = int(
            db.scalar(
                select(func.count(ReportedIssue.id)).where(
                    ReportedIssue.status.in_(["open", "investigating"])
                )
            )
            or 0
        )
        ri_cur = _count_in_window(db, ReportedIssue, ReportedIssue.created_at, cur_start, cur_end)
        ri_prev = _count_in_window(db, ReportedIssue, ReportedIssue.created_at, prev_start, prev_end)
        ri_diff = ri_cur - ri_prev

        total_bookings = int(db.scalar(select(func.count(Booking.id))) or 0)
        b_cur = _count_in_window(db, Booking, Booking.created_at, cur_start, cur_end)
        b_prev = _count_in_window(db, Booking, Booking.created_at, prev_start, prev_end)
        b_change, b_trend = _percent_change(b_cur, b_prev)

        return (
            "Moderation Overview",
            "Monitor users, provider verification and platform activity.",
            [
                DashboardStatItem(
                    key="total_users",
                    title="Total Users",
                    value=f"{total_users:,}",
                    raw_value=float(total_users),
                    change=u_change,
                    description="compared to last month",
                    trend=u_trend,
                ),
                DashboardStatItem(
                    key="pending_verifications",
                    title="Pending Verifications",
                    value=f"{pending_verifications:,}",
                    raw_value=float(pending_verifications),
                    change=f"+{pv_new}",
                    description="awaiting review",
                    trend="up",
                ),
                DashboardStatItem(
                    key="reported_issues",
                    title="Reported Issues",
                    value=f"{reported_issues:,}",
                    raw_value=float(reported_issues),
                    change=f"{'+' if ri_diff >= 0 else ''}{ri_diff}",
                    description="compared to last month",
                    trend="down" if ri_diff > 0 else "up",
                ),
                DashboardStatItem(
                    key="total_bookings",
                    title="Total Bookings",
                    value=f"{total_bookings:,}",
                    raw_value=float(total_bookings),
                    change=b_change,
                    description="platform activity",
                    trend=b_trend,
                ),
            ],
        )

    if role_key == ROLE_SERVICE_PROVIDER:
        provider = db.scalar(
            select(VendorProfile).where(VendorProfile.user_id == user.id)
        )
        if provider is None:
            return (
                "Provider Overview",
                "Track your services, bookings and business performance.",
                [
                    DashboardStatItem(key="total_services", title="Total Services", value="0", raw_value=0, change="+0", description="new services added", trend="up"),
                    DashboardStatItem(key="total_bookings", title="Total Bookings", value="0", raw_value=0, change="0%", description="compared to last month", trend="up"),
                    DashboardStatItem(key="total_revenue", title="Total Revenue", value="₹0", raw_value=0, change="0%", description="compared to last month", trend="up"),
                    DashboardStatItem(key="average_rating", title="Average Rating", value="0.0/5", raw_value=0, change="0.0", description="based on 0 reviews", trend="up"),
                ],
            )

        total_services = int(
            db.scalar(
                select(func.count(Service.id)).where(
                    Service.provider_id == provider.id,
                    Service.is_active.is_(True),
                )
            )
            or 0
        )
        s_new = _count_in_window(
            db, Service, Service.created_at, cur_start, cur_end,
            Service.provider_id == provider.id,
        )

        total_bookings = int(
            db.scalar(
                select(func.count(Booking.id)).where(Booking.provider_id == provider.id)
            )
            or 0
        )
        b_cur = _count_in_window(
            db, Booking, Booking.created_at, cur_start, cur_end,
            Booking.provider_id == provider.id,
        )
        b_prev = _count_in_window(
            db, Booking, Booking.created_at, prev_start, prev_end,
            Booking.provider_id == provider.id,
        )
        b_change, b_trend = _percent_change(b_cur, b_prev)

        total_revenue = float(
            db.scalar(
                select(func.coalesce(func.sum(Booking.amount), 0)).where(
                    Booking.provider_id == provider.id,
                    Booking.status.in_(["confirmed", "completed"]),
                )
            )
            or 0
        )
        r_cur = _sum_in_window(
            db, Booking, Booking.amount, Booking.created_at, cur_start, cur_end,
            Booking.provider_id == provider.id,
            Booking.status.in_(["confirmed", "completed"]),
        )
        r_prev = _sum_in_window(
            db, Booking, Booking.amount, Booking.created_at, prev_start, prev_end,
            Booking.provider_id == provider.id,
            Booking.status.in_(["confirmed", "completed"]),
        )
        r_change, r_trend = _percent_change(r_cur, r_prev)

        rating = float(provider.rating_avg or Decimal("0.0"))
        return (
            "Provider Overview",
            "Track your services, bookings and business performance.",
            [
                DashboardStatItem(
                    key="total_services",
                    title="Total Services",
                    value=f"{total_services:,}",
                    raw_value=float(total_services),
                    change=f"+{s_new}",
                    description="new services added",
                    trend="up",
                ),
                DashboardStatItem(
                    key="total_bookings",
                    title="Total Bookings",
                    value=f"{total_bookings:,}",
                    raw_value=float(total_bookings),
                    change=b_change,
                    description="compared to last month",
                    trend=b_trend,
                ),
                DashboardStatItem(
                    key="total_revenue",
                    title="Total Revenue",
                    value=_format_inr(total_revenue),
                    raw_value=total_revenue,
                    change=r_change,
                    description="compared to last month",
                    trend=r_trend,
                ),
                DashboardStatItem(
                    key="average_rating",
                    title="Average Rating",
                    value=f"{rating:.1f}/5",
                    raw_value=rating,
                    change=f"{provider.rating_count} reviews",
                    description="customer feedback",
                    trend="up",
                ),
            ],
        )

    # Default: End User
    total_events = int(
        db.scalar(select(func.count(Event.id)).where(Event.user_id == user.id)) or 0
    )
    e_cur = _count_in_window(db, Event, Event.created_at, cur_start, cur_end, Event.user_id == user.id)
    e_prev = _count_in_window(db, Event, Event.created_at, prev_start, prev_end, Event.user_id == user.id)
    e_change, e_trend = _percent_change(e_cur, e_prev)

    total_bookings = int(
        db.scalar(select(func.count(Booking.id)).where(Booking.user_id == user.id)) or 0
    )
    b_cur = _count_in_window(db, Booking, Booking.created_at, cur_start, cur_end, Booking.user_id == user.id)
    b_prev = _count_in_window(db, Booking, Booking.created_at, prev_start, prev_end, Booking.user_id == user.id)
    b_change, b_trend = _percent_change(b_cur, b_prev)

    total_spent = float(
        db.scalar(
            select(func.coalesce(func.sum(Booking.amount), 0)).where(
                Booking.user_id == user.id,
                Booking.status.in_(["confirmed", "completed"]),
            )
        )
        or 0
    )
    sp_cur = _sum_in_window(
        db, Booking, Booking.amount, Booking.created_at, cur_start, cur_end,
        Booking.user_id == user.id,
        Booking.status.in_(["confirmed", "completed"]),
    )
    sp_prev = _sum_in_window(
        db, Booking, Booking.amount, Booking.created_at, prev_start, prev_end,
        Booking.user_id == user.id,
        Booking.status.in_(["confirmed", "completed"]),
    )
    sp_change, sp_trend = _percent_change(sp_cur, sp_prev)

    saved_vendors = int(
        db.scalar(
            select(func.count(SavedVendor.provider_id)).where(
                SavedVendor.user_id == user.id
            )
        )
        or 0
    )
    sv_new = int(
        db.scalar(
            select(func.count(SavedVendor.provider_id)).where(
                SavedVendor.user_id == user.id,
                SavedVendor.created_at >= cur_start,
                SavedVendor.created_at < cur_end,
            )
        )
        or 0
    )

    return (
        "Your Event Overview",
        "Manage your events, bookings and saved vendors.",
        [
            DashboardStatItem(
                key="total_events",
                title="Total Events",
                value=f"{total_events:,}",
                raw_value=float(total_events),
                change=e_change,
                description="compared to last month",
                trend=e_trend,
            ),
            DashboardStatItem(
                key="total_bookings",
                title="Total Bookings",
                value=f"{total_bookings:,}",
                raw_value=float(total_bookings),
                change=b_change,
                description="compared to last month",
                trend=b_trend,
            ),
            DashboardStatItem(
                key="total_spent",
                title="Total Spent",
                value=_format_inr(total_spent),
                raw_value=total_spent,
                change=sp_change,
                description="compared to last month",
                trend=sp_trend,
            ),
            DashboardStatItem(
                key="saved_vendors",
                title="Saved Vendors",
                value=f"{saved_vendors:,}",
                raw_value=float(saved_vendors),
                change=f"+{sv_new}",
                description="new vendors saved",
                trend="up",
            ),
        ],
    )


def get_dashboard_charts(
    db: Session,
    user: User,
    role_key: str,
) -> DashboardChartsResponse:
    now = datetime.now(timezone.utc)

    booking_scope = []
    if role_key == ROLE_END_USER:
        booking_scope.append(Booking.user_id == user.id)
    elif role_key == ROLE_SERVICE_PROVIDER:
        provider = db.scalar(
            select(VendorProfile).where(VendorProfile.user_id == user.id)
        )
        if provider is None:
            monthly = [
                MonthlyBookingPoint(month=_month_bounds(now, m)[0].strftime("%b"), bookings=0)
                for m in range(5, -1, -1)
            ]
            statuses = [
                BookingStatusPoint(name=label, value=0)
                for label in ("Confirmed", "Pending", "Completed", "Cancelled")
            ]
            return DashboardChartsResponse(
                monthly_bookings=monthly,
                booking_status=statuses,
            )
        booking_scope.append(Booking.provider_id == provider.id)

    monthly_bookings: list[MonthlyBookingPoint] = []
    for months_back in range(5, -1, -1):
        start, end = _month_bounds(now, months_back)
        count = _count_in_window(
            db, Booking, Booking.created_at, start, end, *booking_scope
        )
        monthly_bookings.append(
            MonthlyBookingPoint(month=start.strftime("%b"), bookings=count)
        )

    status_rows = db.execute(
        select(Booking.status, func.count(Booking.id))
        .where(*booking_scope)
        .group_by(Booking.status)
    ).all()
    status_counts = {str(status_key): int(cnt) for status_key, cnt in status_rows}

    booking_status = [
        BookingStatusPoint(name="Confirmed", value=status_counts.get("confirmed", 0)),
        BookingStatusPoint(name="Pending", value=status_counts.get("pending", 0)),
        BookingStatusPoint(name="Completed", value=status_counts.get("completed", 0)),
        BookingStatusPoint(name="Cancelled", value=status_counts.get("cancelled", 0)),
    ]

    return DashboardChartsResponse(
        monthly_bookings=monthly_bookings,
        booking_status=booking_status,
    )


def get_dashboard_activity(
    db: Session,
    user: User,
    role_key: str,
    limit: int = 10,
) -> list[DashboardActivityItem]:
    stmt = select(ActivityLog)

    if role_key == ROLE_END_USER:
        stmt = stmt.where(
            or_(
                ActivityLog.actor_id == user.id,
                ActivityLog.target_user_id == user.id,
            )
        )
    elif role_key == ROLE_SERVICE_PROVIDER:
        provider = db.scalar(
            select(VendorProfile).where(VendorProfile.user_id == user.id)
        )
        if provider is not None:
            stmt = stmt.where(
                or_(
                    ActivityLog.actor_id == user.id,
                    ActivityLog.target_user_id == user.id,
                    ActivityLog.provider_id == provider.id,
                )
            )
        else:
            stmt = stmt.where(
                or_(
                    ActivityLog.actor_id == user.id,
                    ActivityLog.target_user_id == user.id,
                )
            )

    rows = db.scalars(
        stmt.order_by(ActivityLog.created_at.desc()).limit(limit)
    ).all()

    return [
        DashboardActivityItem(
            id=str(row.id),
            action_type=row.action_type,
            title=row.title,
            description=row.description,
            time=format_relative_time(row.created_at),
            created_at=row.created_at,
        )
        for row in rows
    ]


def get_dashboard_overview(
    db: Session,
    user: User,
) -> DashboardOverviewResponse:
    roles = get_user_role_names(db, user.id)
    role_key = get_primary_role_key(roles)
    role_name = get_role_display_name(role_key)

    heading, description, stats = get_dashboard_stats(db, user, role_key)
    charts = get_dashboard_charts(db, user, role_key)
    activity = get_dashboard_activity(db, user, role_key)

    return DashboardOverviewResponse(
        role=role_name,
        role_key=role_key,
        heading=heading,
        description=description,
        stats=stats,
        charts=charts,
        recent_activity=activity,
    )


def search_dashboard(
    db: Session,
    *,
    user: User,
    query: str,
    limit: int = 15,
) -> DashboardSearchResponse:
    clean_query = query.strip()
    if not clean_query:
        return DashboardSearchResponse(query=clean_query, results=[])

    pattern = f"%{clean_query}%"
    roles = get_user_role_names(db, user.id)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)
    results: list[DashboardSearchItem] = []

    vendors = db.scalars(
        select(VendorProfile)
        .where(
            VendorProfile.is_active.is_(True),
            or_(
                VendorProfile.business_name.ilike(pattern),
                VendorProfile.service_category.ilike(pattern),
                VendorProfile.business_location.ilike(pattern),
            ),
        )
        .limit(5)
    ).all()
    for vendor in vendors:
        results.append(
            DashboardSearchItem(
                id=str(vendor.id),
                type="vendor",
                title=vendor.business_name,
                subtitle=f"{vendor.service_category} • {vendor.business_location}",
                path=f"/catalog/{vendor.id}",
            )
        )

    events = db.scalars(
        select(Event)
        .where(
            Event.user_id == user.id,
            or_(
                Event.title.ilike(pattern),
                Event.location.ilike(pattern),
                Event.event_type.ilike(pattern),
            ),
        )
        .limit(5)
    ).all()
    for event in events:
        results.append(
            DashboardSearchItem(
                id=str(event.id),
                type="event",
                title=event.title,
                subtitle=event.event_type,
                path=f"/dashboard/events/{event.id}",
            )
        )

    if is_staff:
        users = db.scalars(
            select(User)
            .where(
                or_(
                    User.first_name.ilike(pattern),
                    User.last_name.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
            .limit(5)
        ).all()
        for matched_user in users:
            results.append(
                DashboardSearchItem(
                    id=str(matched_user.id),
                    type="user",
                    title=f"{matched_user.first_name} {matched_user.last_name}".strip(),
                    subtitle=matched_user.email,
                    path=f"/dashboard/users",
                )
            )

        apps = db.scalars(
            select(ProviderApplication)
            .where(
                and_(
                    or_(
                        ProviderApplication.business_name.ilike(pattern),
                        ProviderApplication.email.ilike(pattern),
                    )
                )
            )
            .limit(5)
        ).all()
        for app in apps:
            results.append(
                DashboardSearchItem(
                    id=str(app.id),
                    type="provider_application",
                    title=app.business_name,
                    subtitle=f"{app.service_category} • {app.status}",
                    path="/dashboard/verifications",
                )
            )

    return DashboardSearchResponse(query=clean_query, results=results[:limit])
