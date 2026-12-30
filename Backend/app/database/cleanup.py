"""
Manual maintenance CLI for cleaning up expired security/idempotency records.

Dry-run is the default. Deletions execute ONLY when --execute is explicitly set.

Examples:
    python -m app.database.cleanup
    python -m app.database.cleanup --dry-run
    python -m app.database.cleanup --execute --batch-size 500 --max-batches 20
"""

import argparse
import json
import sys

from app.database.session import SessionLocal
from app.services.cleanup_service import (
    DEFAULT_CLEANUP_BATCH_SIZE,
    MAX_CLEANUP_BATCH_SIZE,
    cleanup_expired_records,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Safely inspect or remove expired idempotency_keys, refresh_sessions, "
            "otp_challenges, and password_reset_tokens in bounded batches."
        )
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Count eligible expired records without deleting anything (default).",
    )
    mode_group.add_argument(
        "--execute",
        action="store_true",
        help="Actually delete eligible expired records in batches.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_CLEANUP_BATCH_SIZE,
        help=f"Maximum rows deleted per batch (1..{MAX_CLEANUP_BATCH_SIZE}).",
    )
    parser.add_argument(
        "--max-batches",
        type=int,
        default=None,
        help="Optional maximum number of batches per table.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    dry_run = not args.execute
    db = SessionLocal()
    try:
        summary = cleanup_expired_records(
            db,
            dry_run=dry_run,
            batch_size=args.batch_size,
            max_batches=args.max_batches,
        )
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Expired data cleanup failed. Transaction rolled back.", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
