from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.models.activity_log import ActivityLog
from app.models.associations import user_roles
from app.models.notification import Notification
from app.models.role import Role


def log_activity(
    db: Session,
    *,
    action_type: str,
    title: str,
    description: str,
    actor_id: UUID | None = None,
    target_user_id: UUID | None = None,
    provider_id: UUID | None = None,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
) -> ActivityLog:
    entry = ActivityLog(
        actor_id=actor_id,
        target_user_id=target_user_id,
        provider_id=provider_id,
        action_type=action_type,
        title=title,
        description=description,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    db.add(entry)
    return entry


def create_notification(
    db: Session,
    *,
    user_id: UUID,
    title: str,
    message: str,
    notification_type: str = "info",
) -> Notification:
    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        notification_type=notification_type,
    )
    db.add(notification)
    return notification


def notify_staff(
    db: Session,
    *,
    title: str,
    message: str,
    notification_type: str = "admin",
) -> None:
    staff_ids = db.scalars(
        select(user_roles.c.user_id)
        .distinct()
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.name.in_([ROLE_MODERATOR, ROLE_SUPER_ADMIN]))
    ).all()
    for staff_id in staff_ids:
        create_notification(
            db,
            user_id=staff_id,
            title=title,
            message=message,
            notification_type=notification_type,
        )


def format_relative_time(dt: datetime) -> str:
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = now - dt
    seconds = int(max(delta.total_seconds(), 0))
    if seconds < 60:
        return "Just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    if days == 1:
        return "Yesterday"
    if days < 30:
        return f"{days} days ago"
    return dt.strftime("%b %d, %Y")
