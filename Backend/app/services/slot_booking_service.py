from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import BOOKING_STATUS_LABELS
from app.models.booking import Booking
from app.models.event import Event
from app.models.idempotency_key import IdempotencyKey
from app.models.provider_resource import ProviderResource
from app.models.resource_blackout_date import ResourceBlackoutDate
from app.models.resource_operating_hour import ResourceOperatingHour
from app.models.service import Service
from app.models.service_resource import ServiceResource
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.services.activity_service import create_notification, log_activity
from app.services.resource_service import (
    NON_CANCELLED_BOOKING_STATUSES,
    validate_iana_timezone,
)


BOOKING_CREATE_ENDPOINT = "POST /api/v1/bookings"
IDEMPOTENCY_TTL_HOURS = 24


class BookingServiceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "booking_error",
    ):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


def to_utc_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc)
    return value.replace(tzinfo=timezone.utc)


def _normalize_aware_utc(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise BookingServiceError(
            f"{field_name} must be a timezone-aware ISO-8601 timestamp.",
            status_code=400,
            code="naive_timestamp",
        )
    return value.astimezone(timezone.utc)


def _get_constraint_name(exc: IntegrityError) -> str | None:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    return getattr(diag, "constraint_name", None)


def _resolve_operating_boundary_utc(
    local_date: date,
    wall_time: time,
    tz: ZoneInfo,
    *,
    is_end: bool,
) -> datetime:
    """
    Convert a recurring operating-hour wall-clock boundary `(local_date, wall_time)`
    in `tz` into a deterministic UTC instant.
    - Unique local time: return it directly.
    - Ambiguous DST fall-back time: open uses earliest (fold=0); close uses latest (fold=1).
    - Nonexistent DST spring-forward gap: advance to the first valid UTC instant at/after the gap.
    """
    target = (
        local_date.year,
        local_date.month,
        local_date.day,
        wall_time.hour,
        wall_time.minute,
        wall_time.second,
    )
    candidates: list[datetime] = []
    seen: set[datetime] = set()
    for test_fold in (0, 1):
        localized = datetime(
            local_date.year,
            local_date.month,
            local_date.day,
            wall_time.hour,
            wall_time.minute,
            wall_time.second,
            tzinfo=tz,
            fold=test_fold,
        )
        as_utc = localized.astimezone(timezone.utc)
        rt = as_utc.astimezone(tz)
        if (rt.year, rt.month, rt.day, rt.hour, rt.minute, rt.second) == target:
            if as_utc not in seen:
                seen.add(as_utc)
                candidates.append(as_utc)

    candidates.sort()
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) >= 2:
        return candidates[-1] if is_end else candidates[0]

    # Nonexistent spring-forward gap: binary-search the exact transition UTC minute
    approx_naive = datetime.combine(local_date, wall_time)
    lo_utc = approx_naive.replace(tzinfo=timezone.utc) - timedelta(hours=18)
    hi_utc = approx_naive.replace(tzinfo=timezone.utc) + timedelta(hours=18)

    def _local_naive(u: datetime) -> datetime:
        loc = u.astimezone(tz)
        return loc.replace(tzinfo=None)

    # First locate a tight 2-second bracket where local wall time crosses `approx_naive`
    # Step in 30-minute increments first, then binary search down to the exact second.
    step = timedelta(minutes=30)
    prev = lo_utc
    curr = lo_utc + step
    while curr <= hi_utc:
        if _local_naive(prev) < approx_naive <= _local_naive(curr):
            lo_utc, hi_utc = prev, curr
            break
        prev = curr
        curr += step

    while (hi_utc - lo_utc) > timedelta(seconds=1):
        mid = lo_utc + (hi_utc - lo_utc) / 2
        if _local_naive(mid) < approx_naive:
            lo_utc = mid
        else:
            hi_utc = mid

    return hi_utc.replace(microsecond=0)


def _expand_operating_windows_utc(
    hours: list[ResourceOperatingHour],
    local_dates: list[date],
    tz: ZoneInfo,
) -> list[tuple[datetime, datetime]]:
    windows: list[tuple[datetime, datetime]] = []
    for d in local_dates:
        wd = d.weekday()
        for row in hours:
            if not row.is_active or row.day_of_week != wd:
                continue
            end_date = d + timedelta(days=1) if row.spans_midnight else d
            start_utc = _resolve_operating_boundary_utc(
                d, row.open_time, tz, is_end=False
            )
            end_utc = _resolve_operating_boundary_utc(
                end_date, row.close_time, tz, is_end=True
            )
            if end_utc > start_utc:
                windows.append((start_utc, end_utc))
    windows.sort(key=lambda pair: (pair[0], pair[1]))
    return windows


def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and a_end > b_start


def _compute_available_slots_for_resource(
    db: Session,
    *,
    resource: ProviderResource,
    target_date: date,
    duration_minutes: int,
    tz: ZoneInfo,
    now_utc: datetime,
) -> list[dict[str, str]]:
    hours = list(
        db.scalars(
            select(ResourceOperatingHour)
            .where(
                ResourceOperatingHour.resource_id == resource.id,
                ResourceOperatingHour.is_active.is_(True),
            )
        ).all()
    )
    if not hours:
        return []

    windows = _expand_operating_windows_utc(
        hours,
        [target_date - timedelta(days=1), target_date],
        tz,
    )
    if not windows:
        return []

    range_start = min(w[0] for w in windows)
    range_end = max(w[1] for w in windows)

    blackouts = list(
        db.scalars(
            select(ResourceBlackoutDate).where(
                ResourceBlackoutDate.resource_id == resource.id,
                ResourceBlackoutDate.blackout_start < range_end,
                ResourceBlackoutDate.blackout_end > range_start,
            )
        ).all()
    )
    blackout_ranges = [
        (to_utc_datetime(b.blackout_start), to_utc_datetime(b.blackout_end))
        for b in blackouts
    ]

    timed_bookings = list(
        db.scalars(
            select(Booking).where(
                Booking.resource_id == resource.id,
                Booking.status.in_(NON_CANCELLED_BOOKING_STATUSES),
                Booking.slot_start.is_not(None),
                Booking.slot_end.is_not(None),
                Booking.slot_start < range_end,
                Booking.slot_end > range_start,
            )
        ).all()
    )
    booked_ranges = [
        (to_utc_datetime(b.slot_start), to_utc_datetime(b.slot_end))
        for b in timed_bookings
    ]

    # Legacy date-only bookings block the whole local date for that resource
    has_legacy_booking = (
        db.scalar(
            select(Booking.id)
            .where(
                Booking.resource_id == resource.id,
                Booking.status.in_(NON_CANCELLED_BOOKING_STATUSES),
                Booking.slot_start.is_(None),
                Booking.booking_date == target_date,
            )
            .limit(1)
        )
        is not None
    )
    if has_legacy_booking:
        return []

    duration_delta = timedelta(minutes=duration_minutes)
    interval_delta = timedelta(minutes=int(resource.slot_interval_minutes))

    seen_starts: set[datetime] = set()
    slots: list[dict[str, str]] = []

    for win_start, win_end in windows:
        cursor = win_start
        while cursor + duration_delta <= win_end:
            slot_end = cursor + duration_delta
            local_start = cursor.astimezone(tz)
            if (
                cursor not in seen_starts
                and local_start.date() == target_date
                and cursor > now_utc
                and not any(_overlaps(cursor, slot_end, bs, be) for bs, be in blackout_ranges)
                and not any(_overlaps(cursor, slot_end, rs, re) for rs, re in booked_ranges)
            ):
                seen_starts.add(cursor)
                slots.append(
                    {
                        "slot_start": cursor.isoformat(),
                        "slot_end": slot_end.isoformat(),
                        "local_start": local_start.isoformat(),
                        "local_end": slot_end.astimezone(tz).isoformat(),
                    }
                )
            cursor += interval_delta

    slots.sort(key=lambda item: item["slot_start"])
    return slots


def get_available_slots_for_service(
    db: Session,
    *,
    provider_id: UUID,
    service_id: UUID,
    target_date: date,
    resource_id: UUID | None = None,
) -> dict[str, Any]:
    provider = db.get(VendorProfile, provider_id)
    if provider is None or not provider.is_active:
        raise BookingServiceError(
            "Service provider not found.",
            status_code=404,
            code="provider_not_found",
        )

    service = db.scalar(
        select(Service).where(
            Service.id == service_id,
            Service.provider_id == provider.id,
            Service.is_active.is_(True),
        )
    )
    if service is None:
        raise BookingServiceError(
            "Active service not found for this provider.",
            status_code=404,
            code="service_not_found",
        )

    if not provider.timezone:
        raise BookingServiceError(
            "Provider timezone is not configured.",
            status_code=400,
            code="timezone_not_configured",
        )
    valid_tz = validate_iana_timezone(provider.timezone)
    tz = ZoneInfo(valid_tz)

    if service.duration_minutes is None or service.duration_minutes <= 0:
        raise BookingServiceError(
            "Service duration is not configured.",
            status_code=400,
            code="service_duration_not_configured",
        )

    stmt = (
        select(ProviderResource)
        .join(ServiceResource, ServiceResource.resource_id == ProviderResource.id)
        .where(
            ServiceResource.service_id == service.id,
            ServiceResource.provider_id == provider.id,
            ProviderResource.is_active.is_(True),
        )
        .order_by(ProviderResource.is_default.desc(), ProviderResource.name.asc())
    )
    if resource_id is not None:
        stmt = stmt.where(ProviderResource.id == resource_id)

    resources = list(db.scalars(stmt).all())
    if not resources:
        if resource_id is not None:
            raise BookingServiceError(
                "Selected resource is not actively assigned to this service.",
                status_code=400,
                code="invalid_resource_assignment",
            )
        raise BookingServiceError(
            "No active bookable resources are assigned to this service.",
            status_code=400,
            code="no_active_resources",
        )

    now_utc = datetime.now(timezone.utc)
    configured_count = 0
    resource_payloads: list[dict[str, Any]] = []

    for res in resources:
        if res.slot_interval_minutes is None or res.slot_interval_minutes <= 0:
            resource_payloads.append(
                {
                    "resource_id": str(res.id),
                    "resource_name": res.name,
                    "resource_type": res.resource_type,
                    "slot_interval_minutes": None,
                    "configured": False,
                    "error_code": "slot_interval_not_configured",
                    "slots": [],
                }
            )
            continue

        configured_count += 1
        res_slots = _compute_available_slots_for_resource(
            db,
            resource=res,
            target_date=target_date,
            duration_minutes=int(service.duration_minutes),
            tz=tz,
            now_utc=now_utc,
        )
        resource_payloads.append(
            {
                "resource_id": str(res.id),
                "resource_name": res.name,
                "resource_type": res.resource_type,
                "slot_interval_minutes": int(res.slot_interval_minutes),
                "configured": True,
                "error_code": None,
                "slots": res_slots,
            }
        )

    if configured_count == 0:
        raise BookingServiceError(
            "Slot generation interval is not configured for the assigned resource(s).",
            status_code=400,
            code="slot_interval_not_configured",
        )

    return {
        "provider_id": str(provider.id),
        "service_id": str(service.id),
        "date": target_date.isoformat(),
        "timezone": valid_tz,
        "duration_minutes": int(service.duration_minutes),
        "price": float(service.price),
        "resources": resource_payloads,
    }


def _compute_booking_request_hash(
    *,
    provider_id: UUID,
    service_id: UUID,
    resource_id: UUID,
    event_id: UUID | None,
    slot_start_utc: datetime,
    slot_end_utc: datetime,
    notes: str | None,
) -> str:
    canonical = json.dumps(
        {
            "provider_id": str(provider_id),
            "service_id": str(service_id),
            "resource_id": str(resource_id),
            "event_id": str(event_id) if event_id else None,
            "slot_start": slot_start_utc.isoformat(),
            "slot_end": slot_end_utc.isoformat(),
            "notes": notes.strip() if notes else None,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _serialize_booking_dict(
    *,
    booking: Booking,
    customer: User,
    provider: VendorProfile,
    resource: ProviderResource,
    event: Event | None,
    service: Service,
) -> dict[str, Any]:
    return {
        "id": str(booking.id),
        "user_id": str(booking.user_id),
        "customer_name": f"{customer.first_name} {customer.last_name}".strip(),
        "provider_id": str(booking.provider_id),
        "provider_name": provider.business_name,
        "resource_id": str(booking.resource_id) if booking.resource_id else None,
        "resource_name": resource.name,
        "event_id": str(booking.event_id) if booking.event_id else None,
        "event_title": event.title if event else None,
        "service_id": str(booking.service_id) if booking.service_id else None,
        "service_title": service.title,
        "booking_date": booking.booking_date.isoformat(),
        "slot_start": to_utc_datetime(booking.slot_start).isoformat() if booking.slot_start else None,
        "slot_end": to_utc_datetime(booking.slot_end).isoformat() if booking.slot_end else None,
        "amount": float(booking.amount),
        "status": booking.status,
        "status_label": BOOKING_STATUS_LABELS.get(booking.status, booking.status.upper()),
        "notes": booking.notes,
        "created_at": to_utc_datetime(booking.created_at).isoformat(),
        "updated_at": to_utc_datetime(booking.updated_at).isoformat(),
    }


def _claim_idempotency_key(
    db: Session,
    *,
    user_id: UUID,
    endpoint: str,
    idempotency_key: str,
    request_hash: str,
    now_utc: datetime,
) -> tuple[IdempotencyKey | None, dict[str, Any] | None, int | None]:
    """
    Atomically claim an idempotency key under PostgreSQL READ COMMITTED.
    Returns `(claimed_row, replay_body, replay_status)`:
    - On fresh claim: `(row, None, None)` (caller owns uncommitted `in_progress` row).
    - On completed matching replay: `(None, body, status)`.
    - On expired key: deletes expired row and inserts a fresh claim.
    """
    expires_at = now_utc + timedelta(hours=IDEMPOTENCY_TTL_HOURS)

    for _attempt in range(2):
        insert_stmt = (
            pg_insert(IdempotencyKey)
            .values(
                user_id=user_id,
                endpoint=endpoint,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status="in_progress",
                expires_at=expires_at,
            )
            .on_conflict_do_nothing(
                constraint="uq_idempotency_user_endpoint_key"
            )
            .returning(IdempotencyKey.id)
        )
        inserted_id = db.execute(insert_stmt).scalar_one_or_none()
        if inserted_id is not None:
            claimed = db.get(IdempotencyKey, inserted_id)
            return claimed, None, None

        existing = db.scalar(
            select(IdempotencyKey)
            .where(
                IdempotencyKey.user_id == user_id,
                IdempotencyKey.endpoint == endpoint,
                IdempotencyKey.idempotency_key == idempotency_key,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing is None:
            # Concurrent row was deleted/rolled back between conflict and lock; retry once
            continue

        if to_utc_datetime(existing.expires_at) <= now_utc:
            db.execute(delete(IdempotencyKey).where(IdempotencyKey.id == existing.id))
            db.flush()
            continue

        if existing.request_hash != request_hash:
            raise BookingServiceError(
                "Idempotency-Key was already used with a different booking payload.",
                status_code=409,
                code="idempotency_key_conflict",
            )

        if existing.status == "completed":
            return None, existing.response_body, int(existing.response_status or 201)

        raise BookingServiceError(
            "A booking request with this Idempotency-Key is already in progress.",
            status_code=409,
            code="idempotency_in_progress",
        )

    raise BookingServiceError(
        "Could not acquire idempotency key. Please retry.",
        status_code=409,
        code="idempotency_retry",
    )


def create_slot_booking_idempotent(
    db: Session,
    *,
    user: User,
    idempotency_key: str | None,
    provider_id: UUID,
    service_id: UUID,
    resource_id: UUID,
    event_id: UUID | None,
    slot_start: datetime,
    slot_end: datetime,
    client_amount: Decimal | None,
    notes: str | None,
) -> tuple[dict[str, Any], int, bool]:
    """
    Create a secure, server-priced, overlap-protected, idempotent booking.
    Returns `(response_dict, http_status, is_replay)`.

    Global lock order:
      idempotency_keys (claim) ->
      vendor_profiles (FOR SHARE) ->
      provider_resources (FOR UPDATE) ->
      services (FOR SHARE) ->
      bookings (INSERT protected by GiST exclusion constraint).
    """
    if client_amount is not None:
        raise BookingServiceError(
            "Client-supplied booking amount is not allowed. Price is calculated by the server.",
            status_code=400,
            code="client_amount_not_allowed",
        )

    clean_key = (idempotency_key or "").strip()
    if not clean_key or len(clean_key) > 128:
        raise BookingServiceError(
            "A valid Idempotency-Key header (1-128 characters) is required.",
            status_code=400,
            code="idempotency_key_required",
        )

    slot_start_utc = _normalize_aware_utc(slot_start, "slotStart")
    slot_end_utc = _normalize_aware_utc(slot_end, "slotEnd")
    if slot_end_utc <= slot_start_utc:
        raise BookingServiceError(
            "slotEnd must be after slotStart.",
            status_code=400,
            code="invalid_slot_range",
        )

    now_utc = datetime.now(timezone.utc)
    request_hash = _compute_booking_request_hash(
        provider_id=provider_id,
        service_id=service_id,
        resource_id=resource_id,
        event_id=event_id,
        slot_start_utc=slot_start_utc,
        slot_end_utc=slot_end_utc,
        notes=notes,
    )

    try:
        claimed_key, replay_body, replay_status = _claim_idempotency_key(
            db,
            user_id=user.id,
            endpoint=BOOKING_CREATE_ENDPOINT,
            idempotency_key=clean_key,
            request_hash=request_hash,
            now_utc=now_utc,
        )
        if replay_body is not None:
            db.commit()
            return replay_body, replay_status or 201, True

        # 1. vendor_profiles (FOR SHARE)
        provider = db.scalar(
            select(VendorProfile)
            .where(VendorProfile.id == provider_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if provider is None or not provider.is_active:
            raise BookingServiceError(
                "Service provider not found.",
                status_code=404,
                code="provider_not_found",
            )
        if provider.user_id is not None and provider.user_id == user.id:
            raise BookingServiceError(
                "Providers cannot book their own services.",
                status_code=403,
                code="self_booking_not_allowed",
            )
        if not provider.timezone:
            raise BookingServiceError(
                "Provider timezone is not configured.",
                status_code=400,
                code="timezone_not_configured",
            )
        tz = ZoneInfo(validate_iana_timezone(provider.timezone))

        # 2. provider_resources (FOR UPDATE — serializes concurrent bookings on same resource)
        resource = db.scalar(
            select(ProviderResource)
            .where(
                ProviderResource.id == resource_id,
                ProviderResource.provider_id == provider.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if resource is None:
            raise BookingServiceError(
                "Resource not found for this provider.",
                status_code=404,
                code="resource_not_found",
            )
        if not resource.is_active:
            raise BookingServiceError(
                "Selected resource is inactive and cannot accept bookings.",
                status_code=400,
                code="resource_inactive",
            )
        if resource.slot_interval_minutes is None or resource.slot_interval_minutes <= 0:
            raise BookingServiceError(
                "Slot generation interval is not configured for this resource.",
                status_code=400,
                code="slot_interval_not_configured",
            )

        # 3. services (FOR SHARE)
        service = db.scalar(
            select(Service)
            .where(
                Service.id == service_id,
                Service.provider_id == provider.id,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if service is None or not service.is_active:
            raise BookingServiceError(
                "Active service not found for this provider.",
                status_code=404,
                code="service_not_found",
            )
        if service.duration_minutes is None or service.duration_minutes <= 0:
            raise BookingServiceError(
                "Service duration is not configured.",
                status_code=400,
                code="service_duration_not_configured",
            )

        service_link = db.scalar(
            select(ServiceResource.service_id).where(
                ServiceResource.service_id == service.id,
                ServiceResource.resource_id == resource.id,
                ServiceResource.provider_id == provider.id,
            )
        )
        if service_link is None:
            raise BookingServiceError(
                "Selected resource is not assigned to this service.",
                status_code=400,
                code="invalid_resource_assignment",
            )

        # 4. Past-date & exact duration checks
        if slot_start_utc <= now_utc:
            raise BookingServiceError(
                "Booking slot must be in the future.",
                status_code=400,
                code="past_booking_not_allowed",
            )
        expected_duration = timedelta(minutes=int(service.duration_minutes))
        if (slot_end_utc - slot_start_utc) != expected_duration:
            raise BookingServiceError(
                f"Selected slot duration must exactly match the service duration ({service.duration_minutes} minutes).",
                status_code=400,
                code="invalid_slot_duration",
            )

        # 5. Linked event validation
        event: Event | None = None
        if event_id is not None:
            event = db.get(Event, event_id)
            if event is None or event.user_id != user.id:
                raise BookingServiceError(
                    "Event not found.",
                    status_code=404,
                    code="event_not_found",
                )
            if event.status in ("cancelled", "completed"):
                raise BookingServiceError(
                    f"Cannot link a booking to a {event.status} event.",
                    status_code=400,
                    code="event_not_bookable",
                )

        # 6. Operating-hours containment check (supports overnight windows & DST)
        local_booking_date = slot_start_utc.astimezone(tz).date()
        hours = list(
            db.scalars(
                select(ResourceOperatingHour).where(
                    ResourceOperatingHour.resource_id == resource.id,
                    ResourceOperatingHour.is_active.is_(True),
                )
            ).all()
        )
        windows = _expand_operating_windows_utc(
            hours,
            [local_booking_date - timedelta(days=1), local_booking_date],
            tz,
        )
        fits_window = any(
            win_start <= slot_start_utc and slot_end_utc <= win_end
            for win_start, win_end in windows
        )
        if not fits_window:
            raise BookingServiceError(
                "Selected slot falls outside the resource's active operating hours.",
                status_code=400,
                code="outside_operating_hours",
            )

        # 7. Blackout overlap check
        blackout_conflict = db.scalar(
            select(ResourceBlackoutDate.id)
            .where(
                ResourceBlackoutDate.resource_id == resource.id,
                ResourceBlackoutDate.blackout_start < slot_end_utc,
                ResourceBlackoutDate.blackout_end > slot_start_utc,
            )
            .limit(1)
        )
        if blackout_conflict is not None:
            raise BookingServiceError(
                "Selected slot overlaps a blackout period for this resource.",
                status_code=409,
                code="slot_unavailable",
            )

        # 8. Legacy date-only booking conflict on same resource & local date
        legacy_conflict = db.scalar(
            select(Booking.id)
            .where(
                Booking.resource_id == resource.id,
                Booking.status.in_(NON_CANCELLED_BOOKING_STATUSES),
                Booking.slot_start.is_(None),
                Booking.booking_date == local_booking_date,
            )
            .limit(1)
        )
        if legacy_conflict is not None:
            raise BookingServiceError(
                "Selected slot is unavailable due to an existing booking on this date.",
                status_code=409,
                code="slot_unavailable",
            )

        # 9. Server-authoritative booking creation (price snapshot from active service)
        clean_notes = notes.strip() if notes else None
        booking = Booking(
            user_id=user.id,
            provider_id=provider.id,
            resource_id=resource.id,
            event_id=event_id,
            service_id=service.id,
            booking_date=local_booking_date,
            slot_start=slot_start_utc,
            slot_end=slot_end_utc,
            amount=Decimal(str(service.price)),
            status="pending",
            notes=clean_notes,
        )
        db.add(booking)
        db.flush()

        # 10. Activity log + notifications inside SAME transaction (never duplicated on replay)
        log_activity(
            db,
            action_type="booking_created",
            title="New booking received",
            description=(
                f"{user.first_name} {user.last_name} requested '{service.title}' "
                f"({resource.name}) with {provider.business_name}."
            ),
            actor_id=user.id,
            target_user_id=user.id,
            provider_id=provider.id,
            entity_type="booking",
            entity_id=booking.id,
        )
        if provider.user_id is not None:
            create_notification(
                db,
                user_id=provider.user_id,
                title="New booking request",
                message=(
                    f"{user.first_name} {user.last_name} requested '{service.title}' "
                    f"for {local_booking_date.isoformat()}."
                ),
                notification_type="booking",
            )
        create_notification(
            db,
            user_id=user.id,
            title="Booking submitted",
            message=f"Your booking request with {provider.business_name} is pending confirmation.",
            notification_type="booking",
        )

        # Ensure DB defaults (created_at / updated_at) are populated before caching response
        db.refresh(booking)
        response_dict = _serialize_booking_dict(
            booking=booking,
            customer=user,
            provider=provider,
            resource=resource,
            event=event,
            service=service,
        )

        claimed_key.status = "completed"
        claimed_key.response_status = 201
        claimed_key.response_body = response_dict
        claimed_key.resource_booking_id = booking.id

        db.commit()
        return response_dict, 201, False

    except IntegrityError as exc:
        db.rollback()
        if _get_constraint_name(exc) == "ex_bookings_no_resource_overlap":
            raise BookingServiceError(
                "This time slot is no longer available for the selected resource.",
                status_code=409,
                code="slot_unavailable",
            )
        raise
    except BookingServiceError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
