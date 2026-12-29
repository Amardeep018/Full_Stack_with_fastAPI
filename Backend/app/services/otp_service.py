from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    generate_numeric_otp,
    hash_otp_code,
    verify_otp_hash,
)
from app.models.otp_challenge import OtpChallenge


class OtpError(Exception):
    """Base error for OTP verification/issuance failures."""

    def __init__(self, message: str, status_code: int = 400, code: str = "otp_error"):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class OtpCooldownError(OtpError):
    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = max(int(retry_after_seconds), 1)
        super().__init__(
            f"Please wait {self.retry_after_seconds} seconds before requesting a new code.",
            status_code=429,
            code="otp_cooldown",
        )


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def issue_otp_challenge(
    db: Session,
    *,
    destination: str,
    purpose: str,
    user_id: UUID | None = None,
    enforce_cooldown: bool = True,
) -> tuple[str, OtpChallenge]:
    """
    Create a new 6-digit OTP challenge bound to (user_id, destination, purpose).
    Invalidates any previous unconsumed challenges for the same destination+purpose.
    Does NOT commit the transaction so callers can commit atomically.
    Returns (raw_otp_code, challenge_record).
    """
    normalized_dest = destination.strip().lower()
    now = datetime.now(timezone.utc)

    if enforce_cooldown and settings.otp_resend_cooldown_seconds > 0:
        latest = db.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.destination == normalized_dest,
                OtpChallenge.purpose == purpose,
                OtpChallenge.consumed_at.is_(None),
            )
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
        if latest is not None:
            resend_at = _ensure_utc(latest.resend_available_at)
            if resend_at > now:
                remaining = int((resend_at - now).total_seconds()) + 1
                raise OtpCooldownError(remaining)

    # Invalidate previous unconsumed challenges for this destination + purpose
    db.execute(
        update(OtpChallenge)
        .where(
            OtpChallenge.destination == normalized_dest,
            OtpChallenge.purpose == purpose,
            OtpChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    raw_code = generate_numeric_otp(6)
    code_digest = hash_otp_code(
        code=raw_code,
        destination=normalized_dest,
        purpose=purpose,
    )

    challenge = OtpChallenge(
        user_id=user_id,
        destination=normalized_dest,
        purpose=purpose,
        code_hash=code_digest,
        expires_at=now + timedelta(minutes=settings.otp_expire_minutes),
        attempts=0,
        max_attempts=settings.otp_max_attempts,
        resend_available_at=now
        + timedelta(seconds=settings.otp_resend_cooldown_seconds),
    )
    db.add(challenge)
    db.flush()
    return raw_code, challenge


def verify_otp_challenge(
    db: Session,
    *,
    destination: str,
    purpose: str,
    code: str,
    user_id: UUID | None = None,
) -> OtpChallenge:
    """
    Verify a submitted 6-digit OTP against the latest active challenge.
    Commits failed attempt increments immediately so brute-force attempts persist.
    Marks the challenge consumed on success (caller commits final business change).
    """
    normalized_dest = destination.strip().lower()
    clean_code = code.strip()
    now = datetime.now(timezone.utc)

    stmt = select(OtpChallenge).where(
        OtpChallenge.destination == normalized_dest,
        OtpChallenge.purpose == purpose,
        OtpChallenge.consumed_at.is_(None),
    )
    if user_id is not None:
        stmt = stmt.where(OtpChallenge.user_id == user_id)

    challenge = db.scalar(
        stmt.order_by(OtpChallenge.created_at.desc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if challenge is None:
        raise OtpError(
            "No active verification code found. Please request a new code.",
            status_code=400,
            code="otp_not_found",
        )

    if _ensure_utc(challenge.expires_at) <= now:
        challenge.consumed_at = now
        db.commit()
        raise OtpError(
            "Verification code has expired. Please request a new code.",
            status_code=400,
            code="otp_expired",
        )

    if challenge.attempts >= challenge.max_attempts:
        challenge.consumed_at = now
        db.commit()
        raise OtpError(
            "Maximum verification attempts exceeded. Please request a new code.",
            status_code=429,
            code="otp_max_attempts",
        )

    is_valid = verify_otp_hash(
        code=clean_code,
        destination=normalized_dest,
        purpose=purpose,
        expected_hash=challenge.code_hash,
    )

    if not is_valid:
        challenge.attempts += 1
        remaining = max(challenge.max_attempts - challenge.attempts, 0)
        if remaining == 0:
            challenge.consumed_at = now
            db.commit()
            raise OtpError(
                "Maximum verification attempts exceeded. Please request a new code.",
                status_code=429,
                code="otp_max_attempts",
            )
        db.commit()
        raise OtpError(
            f"Invalid verification code. {remaining} attempt{'s' if remaining != 1 else ''} remaining.",
            status_code=400,
            code="otp_invalid",
        )

    challenge.consumed_at = now
    db.flush()
    return challenge
