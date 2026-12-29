from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_primary_role_key,
    get_role_display_name,
    get_user_role_names,
)
from app.core.constants import ROLE_SUPER_ADMIN
from app.models.associations import user_roles
from app.models.reported_issue import ReportedIssue
from app.models.role import Role
from app.models.user import User
from app.schemas.admin import AdminUserResponse
from app.services.activity_service import create_notification, log_activity


def serialize_admin_user(db: Session, user: User) -> AdminUserResponse:
    roles = get_user_role_names(db, user.id)
    primary_key = get_primary_role_key(roles)
    return AdminUserResponse(
        id=str(user.id),
        first_name=user.first_name,
        last_name=user.last_name,
        name=f"{user.first_name} {user.last_name}".strip(),
        email=user.email,
        role=get_role_display_name(primary_key),
        role_key=primary_key,
        roles=roles,
        is_active=user.is_active,
        is_verified=user.is_verified,
        is_suspended=user.is_suspended,
        created_at=user.created_at,
    )


def list_users(
    db: Session,
    *,
    search: str | None = None,
    role_filter: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[User], int]:
    stmt = select(User)

    if role_filter:
        stmt = (
            stmt.join(user_roles, User.id == user_roles.c.user_id)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(Role.name == role_filter)
            .distinct()
        )

    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                User.first_name.ilike(pattern),
                User.last_name.ilike(pattern),
                User.email.ilike(pattern),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    users = list(
        db.scalars(
            stmt.order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return users, total


def update_user_account(
    db: Session,
    *,
    target_user: User,
    actor: User,
    actor_roles: list[str],
    is_active: bool | None = None,
    is_verified: bool | None = None,
    is_suspended: bool | None = None,
    roles: list[str] | None = None,
) -> AdminUserResponse:
    try:
        # Lock target User row with fresh state before reading roles or mutating account
        locked_user = db.scalar(
            select(User)
            .where(User.id == target_user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_user is None:
            raise LookupError("User not found")

        actor_is_admin = ROLE_SUPER_ADMIN in actor_roles
        target_roles = get_user_role_names(db, locked_user.id)

        if ROLE_SUPER_ADMIN in target_roles and not actor_is_admin:
            raise PermissionError("Only a Super Admin can modify another Super Admin")

        if roles is not None:
            if not actor_is_admin:
                raise PermissionError("Only a Super Admin can change user roles")
            if not roles:
                raise ValueError("A user must have at least one role")
            valid_roles = list(
                db.scalars(select(Role).where(Role.name.in_(roles))).all()
            )
            if len(valid_roles) != len(set(roles)):
                raise ValueError("One or more specified roles do not exist")
            db.execute(delete(user_roles).where(user_roles.c.user_id == locked_user.id))
            for role in valid_roles:
                db.execute(
                    user_roles.insert().values(
                        user_id=locked_user.id,
                        role_id=role.id,
                    )
                )

        if is_active is not None:
            locked_user.is_active = is_active
        if is_verified is not None:
            locked_user.is_verified = is_verified
        if is_suspended is not None:
            if locked_user.id == actor.id and is_suspended:
                raise ValueError("You cannot suspend your own account")
            locked_user.is_suspended = is_suspended

        log_activity(
            db,
            action_type="user_moderated",
            title="User account updated",
            description=f"Account settings updated for {locked_user.email}.",
            actor_id=actor.id,
            target_user_id=locked_user.id,
            entity_type="user",
            entity_id=locked_user.id,
        )
        db.commit()
        db.refresh(locked_user)
        return serialize_admin_user(db, locked_user)
    except Exception:
        db.rollback()
        raise


def update_reported_issue(
    db: Session,
    *,
    issue_id: UUID,
    actor_id: UUID,
    status: str,
    resolution_notes: str | None = None,
) -> ReportedIssue:
    try:
        issue = db.scalar(
            select(ReportedIssue)
            .where(ReportedIssue.id == issue_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if issue is None:
            raise LookupError("Reported issue not found")

        issue.status = status
        if resolution_notes is not None:
            issue.resolution_notes = resolution_notes.strip()

        if status in ("resolved", "dismissed"):
            issue.resolved_by = actor_id
            issue.resolved_at = datetime.now(timezone.utc)

        create_notification(
            db,
            user_id=issue.reporter_id,
            title="Issue report updated",
            message=f"Your reported issue '{issue.subject}' is now {status}.",
            notification_type="issue",
        )
        log_activity(
            db,
            action_type=f"issue_{status}",
            title="Issue report updated",
            description=f"Issue '{issue.subject}' status changed to {status}.",
            actor_id=actor_id,
            target_user_id=issue.reporter_id,
            entity_type="reported_issue",
            entity_id=issue.id,
        )
        db.commit()
        db.refresh(issue)
        return issue
    except Exception:
        db.rollback()
        raise
