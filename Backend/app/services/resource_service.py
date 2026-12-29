from datetime import date, datetime, time, timedelta, timezone
import re
from uuid import UUID
from zoneinfo import ZoneInfo, available_timezones

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.booking import Booking
from app.models.provider_resource import ProviderResource
from app.models.resource_blackout_date import ResourceBlackoutDate
from app.models.resource_operating_hour import ResourceOperatingHour
from app.models.service import Service
from app.models.service_resource import ServiceResource
from app.models.vendor_profile import VendorProfile


NON_CANCELLED_BOOKING_STATUSES = (
    "pending",
    "confirmed",
    "in_progress",
    "completed",
)
FUTURE_ACTIVE_BOOKING_STATUSES = (
    "pending",
    "confirmed",
    "in_progress",
)

LOCAL_DT_PATTERN = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$"
)
TIME_PATTERN = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")

_AVAILABLE_TIMEZONES = frozenset(available_timezones())


class ResourceServiceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "resource_error",
    ):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


# -----------------------------------------
# Timezone, Calendar & DST Helpers
# -----------------------------------------

def validate_iana_timezone(tz_name: str) -> str:
    clean = (tz_name or "").strip()
    if not clean or clean not in _AVAILABLE_TIMEZONES:
        raise ResourceServiceError(
            "Invalid canonical IANA timezone identifier.",
            status_code=400,
            code="invalid_timezone",
        )
    return clean


def resolve_local_datetime_to_utc(
    local_dt_str: str,
    tz_name: str,
    fold: int | None = None,
) -> datetime:
    """
    Convert a local wall-clock string ('YYYY-MM-DDTHH:MM[:SS]') interpreted strictly
    in `tz_name` (IANA) into a timezone-aware UTC datetime.
    Rejects invalid calendar dates, nonexistent spring-forward times, and ambiguous
    fall-back times unless `fold` is explicitly 0 (earlier) or 1 (later).
    """
    valid_tz = validate_iana_timezone(tz_name)
    tz = ZoneInfo(valid_tz)

    match = LOCAL_DT_PATTERN.match((local_dt_str or "").strip())
    if not match:
        raise ResourceServiceError(
            "Invalid local datetime format. Use YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS.",
            status_code=400,
            code="invalid_datetime",
        )

    year, month, day, hour, minute = (int(match.group(i)) for i in range(1, 6))
    second = int(match.group(6)) if match.group(6) else 0

    try:
        date(year, month, day)
    except ValueError:
        raise ResourceServiceError(
            f"Invalid calendar date ({match.group(1)}-{match.group(2)}-{match.group(3)}).",
            status_code=400,
            code="invalid_calendar_date",
        )

    if hour > 23 or minute > 59 or second > 59:
        raise ResourceServiceError(
            "Invalid local time component.",
            status_code=400,
            code="invalid_datetime",
        )

    target = (year, month, day, hour, minute, second)
    candidates: list[datetime] = []
    seen_utc: set[datetime] = set()

    for test_fold in (0, 1):
        localized = datetime(
            year, month, day, hour, minute, second, tzinfo=tz, fold=test_fold
        )
        as_utc = localized.astimezone(timezone.utc)
        round_trip = as_utc.astimezone(tz)
        if (
            round_trip.year,
            round_trip.month,
            round_trip.day,
            round_trip.hour,
            round_trip.minute,
            round_trip.second,
        ) == target:
            if as_utc not in seen_utc:
                seen_utc.add(as_utc)
                candidates.append(as_utc)

    candidates.sort()

    if len(candidates) == 0:
        raise ResourceServiceError(
            f"Local time '{local_dt_str}' does not exist in {valid_tz} due to a daylight-saving transition.",
            status_code=400,
            code="nonexistent_local_time",
        )

    if len(candidates) == 1:
        return candidates[0]

    # Ambiguous DST fall-back time: never silently pick an occurrence
    if fold not in (0, 1):
        earlier_iso = candidates[0].astimezone(tz).isoformat()
        later_iso = candidates[1].astimezone(tz).isoformat()
        raise ResourceServiceError(
            f"Local time '{local_dt_str}' occurs twice in {valid_tz} due to a daylight-saving fall-back. "
            f"Explicitly specify fold=0 ({earlier_iso}) or fold=1 ({later_iso}).",
            status_code=409,
            code="ambiguous_local_time",
        )

    return candidates[fold]


def parse_wall_time(value: str) -> time:
    match = TIME_PATTERN.match((value or "").strip())
    if not match:
        raise ResourceServiceError(
            "Invalid time format. Use HH:MM or HH:MM:SS.",
            status_code=400,
            code="invalid_time",
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3)) if match.group(3) else 0
    if hour > 23 or minute > 59 or second > 59:
        raise ResourceServiceError(
            "Time values must be within 00:00:00 to 23:59:59.",
            status_code=400,
            code="invalid_time",
        )
    return time(hour, minute, second)


def _time_to_seconds(t: time) -> int:
    return t.hour * 3600 + t.minute * 60 + t.second


def validate_operating_hour_windows(rows: list[dict]) -> list[dict]:
    """
    Validate each operating-hour window and check for overlaps across the full
    7-day cyclic week (including overnight spillover and Sunday -> Monday).
    """
    week_seconds = 7 * 86400
    segments: list[tuple[int, int, int]] = []
    normalized: list[dict] = []

    for idx, row in enumerate(rows):
        day = int(row["day_of_week"])
        if day < 0 or day > 6:
            raise ResourceServiceError(
                f"Row {idx + 1}: day_of_week must be between 0 (Monday) and 6 (Sunday).",
                status_code=400,
                code="invalid_operating_hours",
            )

        open_t = parse_wall_time(row["open_time"])
        close_t = parse_wall_time(row["close_time"])
        spans_midnight = bool(row.get("spans_midnight", False))
        is_active = bool(row.get("is_active", True))

        open_sec = _time_to_seconds(open_t)
        close_sec = _time_to_seconds(close_t)

        if spans_midnight:
            if close_sec >= open_sec:
                raise ResourceServiceError(
                    f"Row {idx + 1}: overnight close_time must be earlier than open_time.",
                    status_code=400,
                    code="invalid_operating_hours",
                )
        else:
            if close_sec <= open_sec:
                raise ResourceServiceError(
                    f"Row {idx + 1}: close_time must be later than open_time (or set spans_midnight=true).",
                    status_code=400,
                    code="invalid_operating_hours",
                )

        if is_active:
            start = day * 86400 + open_sec
            end = (day + 1) * 86400 + close_sec if spans_midnight else day * 86400 + close_sec
            if end > week_seconds:
                segments.append((start, week_seconds, idx))
                segments.append((0, end - week_seconds, idx))
            else:
                segments.append((start, end, idx))

        normalized.append(
            {
                "day_of_week": day,
                "open_time": open_t,
                "close_time": close_t,
                "spans_midnight": spans_midnight,
                "is_active": is_active,
            }
        )

    segments.sort(key=lambda item: (item[0], item[1]))
    for i in range(1, len(segments)):
        prev_start, prev_end, prev_idx = segments[i - 1]
        curr_start, _, curr_idx = segments[i]
        if prev_end > curr_start and prev_idx != curr_idx:
            raise ResourceServiceError(
                f"Overlapping active operating windows detected between row {prev_idx + 1} and row {curr_idx + 1}.",
                status_code=400,
                code="overlapping_operating_hours",
            )

    return normalized


# -----------------------------------------
# Locking Helpers (Consistent Top-Down Order)
# -----------------------------------------

def lock_provider_profile(
    db: Session,
    user_id: UUID,
    *,
    for_update: bool = False,
) -> VendorProfile:
    stmt = (
        select(VendorProfile)
        .where(VendorProfile.user_id == user_id)
        .with_for_update(read=not for_update)
        .execution_options(populate_existing=True)
    )
    provider = db.scalar(stmt)
    if provider is None:
        raise ResourceServiceError(
            "No vendor profile linked to this account yet.",
            status_code=404,
            code="provider_not_found",
        )
    return provider


def lock_provider_resource(
    db: Session,
    provider_id: UUID,
    resource_id: UUID,
    *,
    for_update: bool = False,
) -> ProviderResource:
    stmt = (
        select(ProviderResource)
        .where(
            ProviderResource.id == resource_id,
            ProviderResource.provider_id == provider_id,
        )
        .with_for_update(read=not for_update)
        .execution_options(populate_existing=True)
    )
    resource = db.scalar(stmt)
    if resource is None:
        raise ResourceServiceError(
            "Resource not found.",
            status_code=404,
            code="resource_not_found",
        )
    return resource


# -----------------------------------------
# Default Resource Creation (Approval Hook)
# -----------------------------------------

def _validate_slot_interval(slot_interval_minutes: int | None) -> int | None:
    if slot_interval_minutes is None:
        return None
    if isinstance(slot_interval_minutes, bool) or not isinstance(slot_interval_minutes, int) or slot_interval_minutes <= 0:
        raise ResourceServiceError(
            "Slot interval must be a positive whole number of minutes.",
            status_code=400,
            code="invalid_slot_interval",
        )
    return slot_interval_minutes


def _get_unique_constraint_name(exc: IntegrityError) -> str | None:
    orig = getattr(exc, "orig", None)
    if getattr(orig, "sqlstate", None) != "23505":
        return None
    diag = getattr(orig, "diag", None)
    return getattr(diag, "constraint_name", None)


def _handle_resource_unique_violation(exc: IntegrityError) -> None:
    constraint = _get_unique_constraint_name(exc)
    if constraint == "uq_provider_resources_active_name_per_provider":
        raise ResourceServiceError(
            "An active resource with this name already exists for your business.",
            status_code=409,
            code="duplicate_resource_name",
        )
    if constraint == "uq_provider_resources_one_default":
        raise ResourceServiceError(
            "A default resource already exists for this provider.",
            status_code=409,
            code="default_resource_exists",
        )


def _pick_non_conflicting_default_name(db: Session, provider_id: UUID, base_name: str) -> str:
    clean_base = (base_name or "Default Resource").strip() or "Default Resource"
    candidates = [clean_base[:100]]
    suffix = " (Default)"
    candidates.append(f"{clean_base[:100 - len(suffix)]}{suffix}")
    for counter in range(2, 20):
        numbered = f" (Default {counter})"
        candidates.append(f"{clean_base[:100 - len(numbered)]}{numbered}")

    active_names = {
        name.lower()
        for name in db.scalars(
            select(ProviderResource.name).where(
                ProviderResource.provider_id == provider_id,
                ProviderResource.is_active.is_(True),
            )
        ).all()
    }
    for candidate in candidates:
        if candidate.lower() not in active_names:
            return candidate
    raise ResourceServiceError(
        "Unable to assign a non-conflicting name for the provider's default resource.",
        status_code=409,
        code="default_resource_name_conflict",
    )


def ensure_default_resource(
    db: Session,
    provider: VendorProfile,
) -> ProviderResource:
    """
    Create the provider's single default bookable resource if none exists.
    Does NOT commit (caller commits atomically with provider approval).
    Handles case-insensitive name collisions with existing active non-default resources.
    """
    existing = db.scalar(
        select(ProviderResource).where(
            ProviderResource.provider_id == provider.id,
            ProviderResource.is_default.is_(True),
        )
    )
    if existing is not None:
        return existing

    resource_name = (
        _pick_non_conflicting_default_name(db, provider.id, provider.business_name)
        if provider.is_active
        else provider.business_name[:100]
    )

    default_res = ProviderResource(
        provider_id=provider.id,
        name=resource_name,
        resource_type="default",
        description=None,
        slot_interval_minutes=None,
        is_default=True,
        is_active=provider.is_active,
    )
    db.add(default_res)
    db.flush()
    return default_res


# -----------------------------------------
# Provider Timezone Update
# -----------------------------------------

def update_provider_timezone(
    db: Session,
    *,
    user_id: UUID,
    tz_name: str,
) -> VendorProfile:
    valid_tz = validate_iana_timezone(tz_name)
    try:
        provider = lock_provider_profile(db, user_id, for_update=True)
        if provider.timezone == valid_tz:
            db.commit()
            db.refresh(provider)
            return provider

        # Reject timezone changes when future non-cancelled bookings exist
        now_utc = datetime.now(timezone.utc)
        today_local = (
            now_utc.astimezone(ZoneInfo(provider.timezone)).date()
            if provider.timezone
            else now_utc.date()
        )
        future_booking_exists = db.scalar(
            select(Booking.id)
            .where(
                Booking.provider_id == provider.id,
                Booking.status.in_(FUTURE_ACTIVE_BOOKING_STATUSES),
                (
                    (Booking.slot_end.is_not(None) & (Booking.slot_end > now_utc))
                    | (Booking.slot_start.is_(None) & (Booking.booking_date >= today_local))
                ),
            )
            .limit(1)
        )
        if future_booking_exists is not None:
            raise ResourceServiceError(
                "Cannot change provider timezone while future active bookings exist.",
                status_code=409,
                code="timezone_change_blocked",
            )

        provider.timezone = valid_tz
        db.commit()
        db.refresh(provider)
        return provider
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# -----------------------------------------
# Resource CRUD (No Hard Delete)
# -----------------------------------------

def _get_resource_counts(
    db: Session,
    resource_ids: list[UUID],
) -> tuple[dict[UUID, int], dict[UUID, int]]:
    if not resource_ids:
        return {}, {}

    service_rows = db.execute(
        select(
            ServiceResource.resource_id,
            func.count(ServiceResource.service_id),
        )
        .where(ServiceResource.resource_id.in_(resource_ids))
        .group_by(ServiceResource.resource_id)
    ).all()
    service_counts = {rid: int(cnt) for rid, cnt in service_rows}

    day_rows = db.execute(
        select(
            ResourceOperatingHour.resource_id,
            func.count(func.distinct(ResourceOperatingHour.day_of_week)),
        )
        .where(
            ResourceOperatingHour.resource_id.in_(resource_ids),
            ResourceOperatingHour.is_active.is_(True),
        )
        .group_by(ResourceOperatingHour.resource_id)
    ).all()
    day_counts = {rid: int(cnt) for rid, cnt in day_rows}

    return service_counts, day_counts


def list_provider_resources(
    db: Session,
    *,
    user_id: UUID,
) -> tuple[list[ProviderResource], dict[UUID, int], dict[UUID, int]]:
    provider = db.scalar(
        select(VendorProfile).where(VendorProfile.user_id == user_id)
    )
    if provider is None:
        raise ResourceServiceError(
            "No vendor profile linked to this account yet.",
            status_code=404,
            code="provider_not_found",
        )

    resources = list(
        db.scalars(
            select(ProviderResource)
            .where(ProviderResource.provider_id == provider.id)
            .order_by(
                ProviderResource.is_default.desc(),
                ProviderResource.created_at.asc(),
            )
        ).all()
    )
    service_counts, day_counts = _get_resource_counts(
        db, [res.id for res in resources]
    )
    return resources, service_counts, day_counts


def get_provider_resource_detail(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
) -> tuple[ProviderResource, int, int]:
    provider = db.scalar(
        select(VendorProfile).where(VendorProfile.user_id == user_id)
    )
    if provider is None:
        raise ResourceServiceError(
            "No vendor profile linked to this account yet.",
            status_code=404,
            code="provider_not_found",
        )

    resource = db.scalar(
        select(ProviderResource).where(
            ProviderResource.id == resource_id,
            ProviderResource.provider_id == provider.id,
        )
    )
    if resource is None:
        raise ResourceServiceError(
            "Resource not found.",
            status_code=404,
            code="resource_not_found",
        )

    service_counts, day_counts = _get_resource_counts(db, [resource.id])
    return (
        resource,
        service_counts.get(resource.id, 0),
        day_counts.get(resource.id, 0),
    )


def create_provider_resource(
    db: Session,
    *,
    user_id: UUID,
    name: str,
    resource_type: str,
    description: str | None,
    slot_interval_minutes: int | None,
) -> ProviderResource:
    validated_interval = _validate_slot_interval(slot_interval_minutes)
    try:
        provider = lock_provider_profile(db, user_id, for_update=False)
        resource = ProviderResource(
            provider_id=provider.id,
            name=name.strip(),
            resource_type=resource_type.strip(),
            description=description.strip() if description else None,
            slot_interval_minutes=validated_interval,
            is_default=False,
            is_active=True,
        )
        db.add(resource)
        db.flush()
        db.commit()
        db.refresh(resource)
        return resource
    except IntegrityError as exc:
        db.rollback()
        _handle_resource_unique_violation(exc)
        raise
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def update_provider_resource(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
    updates: dict,
) -> tuple[ProviderResource, int, int]:
    if "slot_interval_minutes" in updates:
        _validate_slot_interval(updates["slot_interval_minutes"])
    try:
        provider = lock_provider_profile(db, user_id, for_update=False)
        resource = lock_provider_resource(
            db, provider.id, resource_id, for_update=True
        )

        if "name" in updates and updates["name"] is not None:
            resource.name = updates["name"].strip()
        if "resource_type" in updates and updates["resource_type"] is not None:
            resource.resource_type = updates["resource_type"].strip()
        if "description" in updates:
            raw_desc = updates["description"]
            resource.description = raw_desc.strip() if raw_desc else None
        if "slot_interval_minutes" in updates:
            resource.slot_interval_minutes = updates["slot_interval_minutes"]
        if "is_active" in updates and updates["is_active"] is not None:
            resource.is_active = bool(updates["is_active"])

        db.flush()
        db.commit()
        db.refresh(resource)
        service_counts, day_counts = _get_resource_counts(db, [resource.id])
        return (
            resource,
            service_counts.get(resource.id, 0),
            day_counts.get(resource.id, 0),
        )
    except IntegrityError as exc:
        db.rollback()
        _handle_resource_unique_violation(exc)
        raise
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# -----------------------------------------
# Resource Operating Hours
# -----------------------------------------

def get_resource_availability(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
) -> tuple[VendorProfile, ProviderResource, list[ResourceOperatingHour]]:
    provider = db.scalar(
        select(VendorProfile).where(VendorProfile.user_id == user_id)
    )
    if provider is None:
        raise ResourceServiceError(
            "No vendor profile linked to this account yet.",
            status_code=404,
            code="provider_not_found",
        )
    resource = db.scalar(
        select(ProviderResource).where(
            ProviderResource.id == resource_id,
            ProviderResource.provider_id == provider.id,
        )
    )
    if resource is None:
        raise ResourceServiceError(
            "Resource not found.",
            status_code=404,
            code="resource_not_found",
        )
    hours = list(
        db.scalars(
            select(ResourceOperatingHour)
            .where(ResourceOperatingHour.resource_id == resource.id)
            .order_by(
                ResourceOperatingHour.day_of_week.asc(),
                ResourceOperatingHour.open_time.asc(),
            )
        ).all()
    )
    return provider, resource, hours


def replace_resource_availability(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
    slot_interval_provided: bool,
    slot_interval_minutes: int | None,
    raw_hours: list[dict],
) -> tuple[VendorProfile, ProviderResource, list[ResourceOperatingHour]]:
    if slot_interval_provided:
        _validate_slot_interval(slot_interval_minutes)
    normalized_hours = validate_operating_hour_windows(raw_hours)

    try:
        provider = lock_provider_profile(db, user_id, for_update=False)
        resource = lock_provider_resource(
            db, provider.id, resource_id, for_update=True
        )

        if slot_interval_provided:
            resource.slot_interval_minutes = slot_interval_minutes

        db.execute(
            delete(ResourceOperatingHour).where(
                ResourceOperatingHour.resource_id == resource.id
            )
        )
        new_rows = [
            ResourceOperatingHour(
                resource_id=resource.id,
                day_of_week=item["day_of_week"],
                open_time=item["open_time"],
                close_time=item["close_time"],
                spans_midnight=item["spans_midnight"],
                is_active=item["is_active"],
            )
            for item in normalized_hours
        ]
        db.add_all(new_rows)
        db.commit()

        saved_hours = list(
            db.scalars(
                select(ResourceOperatingHour)
                .where(ResourceOperatingHour.resource_id == resource.id)
                .order_by(
                    ResourceOperatingHour.day_of_week.asc(),
                    ResourceOperatingHour.open_time.asc(),
                )
            ).all()
        )
        db.refresh(resource)
        return provider, resource, saved_hours
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# -----------------------------------------
# Resource Blackouts
# -----------------------------------------

def list_resource_blackouts(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
) -> list[ResourceBlackoutDate]:
    provider = db.scalar(
        select(VendorProfile).where(VendorProfile.user_id == user_id)
    )
    if provider is None:
        raise ResourceServiceError(
            "No vendor profile linked to this account yet.",
            status_code=404,
            code="provider_not_found",
        )
    resource = db.scalar(
        select(ProviderResource).where(
            ProviderResource.id == resource_id,
            ProviderResource.provider_id == provider.id,
        )
    )
    if resource is None:
        raise ResourceServiceError(
            "Resource not found.",
            status_code=404,
            code="resource_not_found",
        )
    return list(
        db.scalars(
            select(ResourceBlackoutDate)
            .where(ResourceBlackoutDate.resource_id == resource.id)
            .order_by(ResourceBlackoutDate.blackout_start.asc())
        ).all()
    )


def _find_blackout_booking_conflict(
    db: Session,
    *,
    provider: VendorProfile,
    resource_id: UUID,
    blackout_start_utc: datetime,
    blackout_end_utc: datetime,
) -> Booking | None:
    # 1. Timed bookings on this resource overlapping [blackout_start, blackout_end)
    timed_conflict = db.scalar(
        select(Booking)
        .where(
            Booking.resource_id == resource_id,
            Booking.status.in_(NON_CANCELLED_BOOKING_STATUSES),
            Booking.slot_start.is_not(None),
            Booking.slot_end.is_not(None),
            text(
                "tstzrange(bookings.slot_start, bookings.slot_end, '[)') "
                "&& tstzrange(:bs, :be, '[)')"
            ),
        )
        .params(bs=blackout_start_utc, be=blackout_end_utc)
        .limit(1)
    )
    if timed_conflict is not None:
        return timed_conflict

    # 2. Legacy date-only bookings on this resource falling inside covered local dates
    if provider.timezone:
        tz = ZoneInfo(provider.timezone)
        local_start_date = blackout_start_utc.astimezone(tz).date()
        # Subtract 1 microsecond so an exclusive midnight end doesn't pull in the next day
        local_end_date = (
            blackout_end_utc - timedelta(microseconds=1)
        ).astimezone(tz).date()
        legacy_conflict = db.scalar(
            select(Booking)
            .where(
                Booking.resource_id == resource_id,
                Booking.status.in_(NON_CANCELLED_BOOKING_STATUSES),
                Booking.slot_start.is_(None),
                Booking.booking_date >= local_start_date,
                Booking.booking_date <= local_end_date,
            )
            .limit(1)
        )
        if legacy_conflict is not None:
            return legacy_conflict

    return None


def create_resource_blackout(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
    blackout_start_local: str,
    blackout_end_local: str,
    start_fold: int | None = None,
    end_fold: int | None = None,
    reason: str | None = None,
) -> ResourceBlackoutDate:
    """
    Create a resource blackout using provider-local wall-clock strings.
    Always validates calendar dates and DST transitions server-side using the
    authenticated provider's IANA timezone and persists timezone-aware UTC.
    """
    try:
        provider = lock_provider_profile(db, user_id, for_update=False)
        resource = lock_provider_resource(
            db, provider.id, resource_id, for_update=True
        )

        if not provider.timezone:
            raise ResourceServiceError(
                "Configure a canonical IANA provider timezone before adding blackout periods.",
                status_code=400,
                code="timezone_not_configured",
            )
        validate_iana_timezone(provider.timezone)

        if not blackout_start_local or not blackout_start_local.strip():
            raise ResourceServiceError(
                "blackoutStartLocal is required.",
                status_code=400,
                code="invalid_blackout_range",
            )
        if not blackout_end_local or not blackout_end_local.strip():
            raise ResourceServiceError(
                "blackoutEndLocal is required.",
                status_code=400,
                code="invalid_blackout_range",
            )
        if start_fold not in (None, 0, 1) or end_fold not in (None, 0, 1):
            raise ResourceServiceError(
                "DST fold selection must be 0 (earlier occurrence) or 1 (later occurrence).",
                status_code=400,
                code="invalid_fold",
            )

        start_utc = resolve_local_datetime_to_utc(
            blackout_start_local, provider.timezone, fold=start_fold
        )
        end_utc = resolve_local_datetime_to_utc(
            blackout_end_local, provider.timezone, fold=end_fold
        )

        if end_utc <= start_utc:
            raise ResourceServiceError(
                "Blackout end time must be after start time.",
                status_code=400,
                code="invalid_blackout_range",
            )

        conflict = _find_blackout_booking_conflict(
            db,
            provider=provider,
            resource_id=resource.id,
            blackout_start_utc=start_utc,
            blackout_end_utc=end_utc,
        )
        if conflict is not None:
            raise ResourceServiceError(
                "This blackout overlaps an existing non-cancelled booking and cannot be added.",
                status_code=409,
                code="blackout_conflicts_with_booking",
            )

        blackout = ResourceBlackoutDate(
            resource_id=resource.id,
            blackout_start=start_utc,
            blackout_end=end_utc,
            reason=reason.strip() if reason else None,
        )
        db.add(blackout)
        db.commit()
        db.refresh(blackout)
        return blackout
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def delete_resource_blackout(
    db: Session,
    *,
    user_id: UUID,
    resource_id: UUID,
    blackout_id: UUID,
) -> None:
    try:
        provider = lock_provider_profile(db, user_id, for_update=False)
        resource = lock_provider_resource(
            db, provider.id, resource_id, for_update=True
        )
        blackout = db.scalar(
            select(ResourceBlackoutDate).where(
                ResourceBlackoutDate.id == blackout_id,
                ResourceBlackoutDate.resource_id == resource.id,
            )
        )
        if blackout is None:
            raise ResourceServiceError(
                "Blackout period not found.",
                status_code=404,
                code="blackout_not_found",
            )
        db.delete(blackout)
        db.commit()
    except ResourceServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# -----------------------------------------
# Service-Resource Assignment Helpers
# -----------------------------------------

def get_service_resource_map(
    db: Session,
    service_ids: list[UUID],
) -> tuple[dict[UUID, list[UUID]], dict[UUID, bool]]:
    if not service_ids:
        return {}, {}

    rows = db.execute(
        select(
            ServiceResource.service_id,
            ServiceResource.resource_id,
            ProviderResource.is_active,
        )
        .join(
            ProviderResource,
            ProviderResource.id == ServiceResource.resource_id,
        )
        .where(ServiceResource.service_id.in_(service_ids))
        .order_by(ServiceResource.created_at.asc())
    ).all()

    resource_map: dict[UUID, list[UUID]] = {sid: [] for sid in service_ids}
    has_active_map: dict[UUID, bool] = {sid: False for sid in service_ids}
    for sid, rid, is_active in rows:
        resource_map[sid].append(rid)
        if is_active:
            has_active_map[sid] = True

    return resource_map, has_active_map


def lock_provider_resources_for_service(
    db: Session,
    *,
    provider_id: UUID,
    requested_resource_ids: list[UUID],
) -> list[ProviderResource]:
    """
    Lock target provider_resources FOR SHARE ordered by id ASC and verify that
    every requested resource exists and belongs to `provider_id`.
    Does NOT read `service_resources`, allowing callers to strictly preserve:
    vendor_profiles (FOR SHARE) -> provider_resources (FOR SHARE, id ASC) ->
    services (FOR UPDATE) -> read/write service_resources.
    """
    unique_ids = sorted(set(requested_resource_ids), key=lambda u: str(u))
    if not unique_ids:
        return []

    rows = list(
        db.scalars(
            select(ProviderResource)
            .where(
                ProviderResource.id.in_(unique_ids),
                ProviderResource.provider_id == provider_id,
            )
            .order_by(ProviderResource.id.asc())
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
    )
    if len(rows) != len(unique_ids):
        raise ResourceServiceError(
            "One or more selected resources do not exist or do not belong to your provider account.",
            status_code=400,
            code="invalid_resource_assignment",
        )
    return rows


def validate_active_or_existing_resources(
    locked_resources: list[ProviderResource],
    *,
    existing_resource_ids: set[UUID],
) -> list[UUID]:
    """
    Validate locked resources against FRESH `existing_resource_ids` read after
    acquiring `services FOR UPDATE`. Allows keeping an already-assigned
    inactive resource, but rejects newly assigning any inactive resource.
    """
    for res in locked_resources:
        if not res.is_active and res.id not in existing_resource_ids:
            raise ResourceServiceError(
                f"Resource '{res.name}' is inactive and cannot be newly assigned.",
                status_code=400,
                code="inactive_resource_assignment",
            )
    return [res.id for res in locked_resources]


def lock_and_validate_service_resources(
    db: Session,
    *,
    provider_id: UUID,
    requested_resource_ids: list[UUID],
    existing_resource_ids: set[UUID] | None = None,
) -> list[UUID]:
    """
    Lock target provider_resources FOR SHARE ordered by id ASC and validate
    ownership and active status against `existing_resource_ids`.
    """
    locked_rows = lock_provider_resources_for_service(
        db,
        provider_id=provider_id,
        requested_resource_ids=requested_resource_ids,
    )
    return validate_active_or_existing_resources(
        locked_rows,
        existing_resource_ids=existing_resource_ids or set(),
    )


def sync_service_resources(
    db: Session,
    *,
    provider_id: UUID,
    service: Service,
    requested_resource_ids: list[UUID],
    existing_resource_ids: set[UUID] | None = None,
    already_validated_ids: list[UUID] | None = None,
) -> None:
    """
    Replace service_resources mappings inside the caller's transaction.
    Caller may pass `already_validated_ids` to preserve strict lock ordering:
    vendor_profiles (FOR SHARE) -> provider_resources (FOR SHARE) -> services (FOR UPDATE).
    """
    unique_ids = (
        already_validated_ids
        if already_validated_ids is not None
        else lock_and_validate_service_resources(
            db,
            provider_id=provider_id,
            requested_resource_ids=requested_resource_ids,
            existing_resource_ids=existing_resource_ids,
        )
    )

    db.execute(
        delete(ServiceResource).where(ServiceResource.service_id == service.id)
    )
    for rid in unique_ids:
        db.add(
            ServiceResource(
                service_id=service.id,
                resource_id=rid,
                provider_id=provider_id,
            )
        )
    db.flush()
