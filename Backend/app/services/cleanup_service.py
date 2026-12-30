from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy import and_, delete, func, select
from sqlalchemy.orm import Session

from app.models.idempotency_key import IdempotencyKey
from app.models.otp_challenge import OtpChallenge
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_session import RefreshSession

logger = logging.getLogger("wsegvp.cleanup")

DEFAULT_CLEANUP_BATCH_SIZE = 500
MAX_CLEANUP_BATCH_SIZE = 5000


def _ensure_utc(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Cleanup cutoff timestamp must be timezone-aware.")
    return now.astimezone(timezone.utc)


def _cleanup_specs(cutoff: datetime) -> list[tuple[str, Any, Any]]:
    """
    Define conservative, audit-safe expiry predicates for each table:

    - idempotency_keys: delete when expires_at <= cutoff (completed or abandoned
      in_progress rows whose 24h replay TTL has fully elapsed; zero child FKs).
    - refresh_sessions: delete when expires_at <= cutoff. Unexpired revoked rows
      are deliberately RETAINED until expires_at so refresh-token reuse detection
      remains effective across the full token lifetime.
    - otp_challenges: delete when expires_at <= cutoff AND
      resend_available_at <= cutoff. Preserves unexpired consumed challenges and
      any active resend cooldown window.
    - password_reset_tokens: delete when expires_at <= cutoff. Unexpired used rows
      are deliberately RETAINED until expires_at to preserve single-use audit state.
    """
    return [
        (
            "idempotency_keys",
            IdempotencyKey,
            IdempotencyKey.expires_at <= cutoff,
        ),
        (
            "refresh_sessions",
            RefreshSession,
            RefreshSession.expires_at <= cutoff,
        ),
        (
            "otp_challenges",
            OtpChallenge,
            and_(
                OtpChallenge.expires_at <= cutoff,
                OtpChallenge.resend_available_at <= cutoff,
            ),
        ),
        (
            "password_reset_tokens",
            PasswordResetToken,
            PasswordResetToken.expires_at <= cutoff,
        ),
    ]


def cleanup_expired_records(
    db: Session,
    *,
    dry_run: bool = True,
    batch_size: int = DEFAULT_CLEANUP_BATCH_SIZE,
    max_batches: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Inspect or delete expired security/idempotency records in bounded batches.

    - Defaults to dry_run=True (zero deletions).
    - Never loads full expired rows into memory (selects primary keys only).
    - Commits each deleted batch independently and rolls back on failure.
    - Never logs or returns personal data, tokens, hashes, or row payloads.
    """
    if batch_size < 1 or batch_size > MAX_CLEANUP_BATCH_SIZE:
        raise ValueError(
            f"batch_size must be between 1 and {MAX_CLEANUP_BATCH_SIZE}."
        )
    if max_batches is not None and max_batches < 1:
        raise ValueError("max_batches must be a positive integer when provided.")

    cutoff = _ensure_utc(now)
    counts: dict[str, int] = {}
    batches_executed: dict[str, int] = {}

    for table_name, model, condition in _cleanup_specs(cutoff):
        if dry_run:
            eligible = int(
                db.scalar(
                    select(func.count(model.id)).where(condition)
                )
                or 0
            )
            counts[table_name] = eligible
            batches_executed[table_name] = 0
            continue

        deleted_total = 0
        table_batches = 0

        while True:
            if max_batches is not None and table_batches >= max_batches:
                break

            try:
                batch_ids = list(
                    db.scalars(
                        select(model.id)
                        .where(condition)
                        .order_by(model.expires_at.asc(), model.id.asc())
                        .limit(batch_size)
                    ).all()
                )
                if not batch_ids:
                    break

                result = db.execute(
                    delete(model).where(model.id.in_(batch_ids))
                )
                db.commit()

                rowcount = result.rowcount
                deleted_in_batch = (
                    rowcount if rowcount is not None and rowcount >= 0 else len(batch_ids)
                )
                deleted_total += deleted_in_batch
                table_batches += 1

                if len(batch_ids) < batch_size:
                    break
            except Exception as exc:
                db.rollback()
                logger.error(
                    "Expired data cleanup failed for %s (%s).",
                    table_name,
                    type(exc).__name__,
                )
                raise

        counts[table_name] = deleted_total
        batches_executed[table_name] = table_batches

    total = sum(counts.values())
    logger.info(
        "Expired data cleanup finished (dry_run=%s, total=%d, counts=%s).",
        dry_run,
        total,
        counts,
    )

    return {
        "dry_run": dry_run,
        "cutoff": cutoff.isoformat(),
        "batch_size": batch_size,
        "counts": counts,
        "batches_executed": batches_executed,
        "total": total,
    }
