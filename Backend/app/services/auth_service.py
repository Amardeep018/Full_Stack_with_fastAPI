from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    get_primary_role_key,
    get_role_display_name,
    get_user_permissions,
    get_user_role_names,
)
from app.core.config import settings
from app.core.constants import ROLE_END_USER, OTP_PURPOSE_REGISTRATION_EMAIL
from app.core.email import (
    send_password_reset_email,
    send_registration_otp_email,
    send_welcome_email,
)
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.associations import user_roles
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_session import RefreshSession
from app.models.role import Role
from app.models.user import User
from app.schemas.auth import UserProfileResponse
from app.services.activity_service import create_notification, log_activity
from app.services.otp_service import (
    OtpError,
    issue_otp_challenge,
    verify_otp_challenge,
)


class EmailNotVerifiedError(PermissionError):
    """Raised when an unverified user attempts to sign in."""


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def build_user_profile(db: Session, user: User) -> UserProfileResponse:
    role_names = get_user_role_names(db, user.id)
    if not role_names:
        role_names = [ROLE_END_USER]
    primary_key = get_primary_role_key(role_names)
    permissions = get_user_permissions(db, user.id)
    return UserProfileResponse(
        id=str(user.id),
        first_name=user.first_name,
        last_name=user.last_name,
        name=f"{user.first_name} {user.last_name}".strip(),
        email=user.email,
        role=get_role_display_name(primary_key),
        role_key=primary_key,
        roles=role_names,
        permissions=permissions,
        is_active=user.is_active,
        is_verified=user.is_verified,
        is_suspended=user.is_suspended,
        created_at=user.created_at,
    )


def register_customer(
    db: Session,
    first_name: str,
    last_name: str,
    email: str,
    password: str,
) -> tuple[User, bool]:
    """
    Register a new customer in unverified state, assign end_user role,
    issue a 6-digit HMAC-hashed OTP challenge, and send verification email.
    Returns (user, email_sent).
    """
    normalized_email = email.strip().lower()

    existing_user = db.scalar(
        select(User).where(User.email == normalized_email)
    )
    if existing_user:
        if not existing_user.is_verified:
            raise OtpError(
                "This email is already registered but not verified yet. Please verify your email or request a new OTP.",
                status_code=409,
                code="email_unverified_exists",
            )
        raise ValueError("Email is already registered")

    customer_role = db.scalar(
        select(Role).where(Role.name == ROLE_END_USER)
    )
    if customer_role is None:
        raise RuntimeError("Default customer role is not configured")

    hashed_password = hash_password(password)

    new_user = User(
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        email=normalized_email,
        password_hash=hashed_password,
        is_active=True,
        is_verified=False,
        is_suspended=False,
    )

    try:
        db.add(new_user)
        db.flush()

        db.execute(
            user_roles.insert().values(
                user_id=new_user.id,
                role_id=customer_role.id,
            )
        )

        raw_otp, _ = issue_otp_challenge(
            db,
            destination=normalized_email,
            purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
            user_id=new_user.id,
            enforce_cooldown=False,
        )

        log_activity(
            db,
            action_type="user_registered",
            title="New user registered",
            description=f"{new_user.first_name} {new_user.last_name} registered (pending email verification).",
            actor_id=new_user.id,
            target_user_id=new_user.id,
            entity_type="user",
            entity_id=new_user.id,
        )

        db.commit()
        db.refresh(new_user)

    except IntegrityError:
        db.rollback()
        raise ValueError("Email is already registered")
    except Exception:
        db.rollback()
        raise

    email_sent = send_registration_otp_email(
        to_email=new_user.email,
        first_name=new_user.first_name,
        otp_code=raw_otp,
        expires_minutes=settings.otp_expire_minutes,
    )
    return new_user, email_sent


def verify_registration_email(
    db: Session,
    email: str,
    otp_code: str,
) -> User:
    """
    Verify a customer's registration OTP and activate their verified status.
    """
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        raise OtpError(
            "Invalid verification request. Please check your email and code.",
            status_code=400,
            code="otp_invalid",
        )

    if user.is_verified:
        return user

    verify_otp_challenge(
        db,
        destination=normalized_email,
        purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
        code=otp_code,
        user_id=user.id,
    )

    now = datetime.now(timezone.utc)
    user.is_verified = True
    user.email_verified_at = now

    create_notification(
        db,
        user_id=user.id,
        title="Welcome to WSEGVP",
        message="Your email is verified and your account is ready! Start planning your events.",
        notification_type="welcome",
    )
    log_activity(
        db,
        action_type="email_verified",
        title="Email verified",
        description=f"{user.first_name} {user.last_name} verified their email address.",
        actor_id=user.id,
        target_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
    )

    db.commit()
    db.refresh(user)

    send_welcome_email(to_email=user.email, first_name=user.first_name)
    return user


def resend_registration_otp(
    db: Session,
    email: str,
) -> bool:
    """
    Re-issue a registration OTP if an unverified account exists.
    Returns True if an email was queued, False silently for unknown/already-verified accounts
    (to avoid email enumeration).
    Raises OtpCooldownError if called before the 60-second cooldown elapses.
    """
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or user.is_verified or not user.is_active or user.is_suspended:
        return False

    try:
        raw_otp, _ = issue_otp_challenge(
            db,
            destination=normalized_email,
            purpose=OTP_PURPOSE_REGISTRATION_EMAIL,
            user_id=user.id,
            enforce_cooldown=True,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return send_registration_otp_email(
        to_email=user.email,
        first_name=user.first_name,
        otp_code=raw_otp,
        expires_minutes=settings.otp_expire_minutes,
    )


def create_refresh_session(
    db: Session,
    user_id: UUID,
    remember_me: bool = False,
) -> tuple[str, datetime]:
    raw_token = generate_opaque_token(48)
    token_hash = hash_token(raw_token)
    ttl_days = (
        settings.refresh_token_remember_days
        if remember_me
        else settings.refresh_token_expire_days
    )
    expires_at = datetime.now(timezone.utc) + timedelta(days=ttl_days)

    session = RefreshSession(
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(session)
    db.flush()
    return raw_token, expires_at


def login_user(
    db: Session,
    email: str,
    password: str,
    remember_me: bool = False,
) -> tuple[str, str, datetime, UserProfileResponse]:
    """
    Authenticate user credentials and issue access + refresh tokens.
    Raises PermissionError for inactive/suspended accounts, ValueError for bad credentials.
    """
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))

    if user is None or not verify_password(password, user.password_hash):
        raise ValueError("Invalid email or password")

    if not user.is_active:
        raise PermissionError("Your account is inactive")

    if user.is_suspended:
        raise PermissionError("Your account has been suspended")

    if not user.is_verified:
        raise EmailNotVerifiedError(
            "Please verify your email address before signing in."
        )

    try:
        profile = build_user_profile(db, user)
        access_token = create_access_token(
            user_id=str(user.id),
            role=profile.role_key,
        )
        refresh_token, refresh_expires_at = create_refresh_session(
            db,
            user_id=user.id,
            remember_me=remember_me,
        )
        db.commit()
        return access_token, refresh_token, refresh_expires_at, profile
    except Exception:
        db.rollback()
        raise


def rotate_refresh_session(
    db: Session,
    raw_refresh_token: str,
) -> tuple[str, str, datetime, UserProfileResponse]:
    """
    Validate an existing refresh token, revoke it, and issue a new pair.
    """
    token_hash = hash_token(raw_refresh_token)
    now = datetime.now(timezone.utc)

    existing_session = db.scalar(
        select(RefreshSession)
        .where(RefreshSession.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if existing_session is None:
        raise ValueError("Invalid refresh session")

    if existing_session.revoked_at is not None:
        # Possible token reuse: revoke all active sessions for safety
        revoke_all_user_sessions(db, existing_session.user_id)
        db.commit()
        raise ValueError("Refresh session has been revoked")

    if _ensure_utc(existing_session.expires_at) <= now:
        existing_session.revoked_at = now
        db.commit()
        raise ValueError("Refresh session has expired")

    user = db.get(User, existing_session.user_id)
    if user is None or not user.is_active or user.is_suspended:
        existing_session.revoked_at = now
        db.commit()
        raise PermissionError("Account is not permitted to sign in")

    # Preserve longer lifetime if original session had a remember-me window
    remaining_ttl = _ensure_utc(existing_session.expires_at) - _ensure_utc(
        existing_session.created_at
    )
    remember_me = remaining_ttl.days > settings.refresh_token_expire_days

    try:
        existing_session.revoked_at = now
        new_refresh_token, new_expires_at = create_refresh_session(
            db,
            user_id=user.id,
            remember_me=remember_me,
        )
        profile = build_user_profile(db, user)
        new_access_token = create_access_token(
            user_id=str(user.id),
            role=profile.role_key,
        )
        db.commit()
        return new_access_token, new_refresh_token, new_expires_at, profile
    except Exception:
        db.rollback()
        raise


def revoke_refresh_session(db: Session, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token_hash = hash_token(raw_refresh_token)
    now = datetime.now(timezone.utc)
    db.execute(
        update(RefreshSession)
        .where(
            RefreshSession.token_hash == token_hash,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.commit()


def revoke_all_user_sessions(db: Session, user_id: UUID) -> None:
    now = datetime.now(timezone.utc)
    db.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def request_password_reset(db: Session, email: str) -> None:
    """
    Create a single-use password reset token if an active account exists and send email.
    Always returns silently to prevent user enumeration.
    """
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not user.is_active or user.is_suspended:
        return

    now = datetime.now(timezone.utc)
    raw_token = generate_opaque_token(32)
    token_hash = hash_token(raw_token)
    expires_at = now + timedelta(minutes=settings.password_reset_expire_minutes)

    try:
        # Invalidate previous unused reset tokens for this user
        db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(reset_record)
        db.commit()
    except Exception:
        db.rollback()
        raise

    send_password_reset_email(
        to_email=user.email,
        first_name=user.first_name,
        reset_token=raw_token,
    )


def reset_password_with_token(
    db: Session,
    raw_token: str,
    new_password: str,
) -> None:
    token_hash = hash_token(raw_token)
    now = datetime.now(timezone.utc)

    record = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if record is None or record.used_at is not None:
        raise ValueError("Invalid or already used password reset token")

    if _ensure_utc(record.expires_at) <= now:
        raise ValueError("Password reset token has expired")

    user = db.get(User, record.user_id)
    if user is None or not user.is_active or user.is_suspended:
        raise ValueError("Account is not eligible for password reset")

    try:
        user.password_hash = hash_password(new_password)
        record.used_at = now
        revoke_all_user_sessions(db, user.id)
        create_notification(
            db,
            user_id=user.id,
            title="Password updated",
            message="Your account password was successfully reset. All previous sessions were signed out.",
            notification_type="security",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def change_user_password(
    db: Session,
    user: User,
    current_password: str,
    new_password: str,
) -> None:
    if not verify_password(current_password, user.password_hash):
        raise ValueError("Current password is incorrect")

    try:
        user.password_hash = hash_password(new_password)
        revoke_all_user_sessions(db, user.id)
        create_notification(
            db,
            user_id=user.id,
            title="Password changed",
            message="Your password was updated successfully.",
            notification_type="security",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def update_user_profile(
    db: Session,
    user: User,
    first_name: str | None = None,
    last_name: str | None = None,
) -> UserProfileResponse:
    if first_name is not None:
        user.first_name = first_name.strip()
    if last_name is not None:
        user.last_name = last_name.strip()

    try:
        db.commit()
        db.refresh(user)
        return build_user_profile(db, user)
    except Exception:
        db.rollback()
        raise
