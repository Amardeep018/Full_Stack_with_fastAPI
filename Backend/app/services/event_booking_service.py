from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import (
    ALLOWED_BOOKING_TRANSITIONS,
    BOOKING_EARLY_START_MINUTES,
    ROLE_MODERATOR,
    ROLE_SUPER_ADMIN,
)
from app.models.booking import Booking
from app.models.event import Event
from app.models.review import Review
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.services.activity_service import create_notification, log_activity
from app.services.slot_booking_service import BookingServiceError, to_utc_datetime


def create_event(
    db: Session,
    *,
    user_id: UUID,
    title: str,
    event_type: str,
    event_date: date | None,
    location: str | None,
    guest_count: int,
    budget: Decimal,
    notes: str | None,
) -> Event:
    event = Event(
        user_id=user_id,
        title=title.strip(),
        event_type=event_type.strip(),
        event_date=event_date,
        location=location.strip() if location else None,
        guest_count=guest_count,
        budget=budget,
        notes=notes.strip() if notes else None,
        status="planning",
    )
    try:
        db.add(event)
        db.flush()
        log_activity(
            db,
            action_type="event_created",
            title="New event created",
            description=f"Event '{event.title}' was added to the planner.",
            actor_id=user_id,
            target_user_id=user_id,
            entity_type="event",
            entity_id=event.id,
        )
        db.commit()
        db.refresh(event)
        return event
    except Exception:
        db.rollback()
        raise


def list_user_events(db: Session, user_id: UUID) -> list[Event]:
    return list(
        db.scalars(
            select(Event)
            .where(Event.user_id == user_id)
            .order_by(Event.created_at.desc())
        ).all()
    )


def create_booking(
    db: Session,
    *,
    user: User,
    provider_id: UUID,
    event_id: UUID | None,
    service_id: UUID | None,
    booking_date: date,
    amount: Decimal | None,
    notes: str | None,
) -> Booking:
    provider = db.get(VendorProfile, provider_id)
    if provider is None or not provider.is_active:
        raise LookupError("Service provider not found")

    if event_id is not None:
        event = db.get(Event, event_id)
        if event is None or event.user_id != user.id:
            raise LookupError("Event not found")

    resolved_amount = amount if amount is not None else Decimal("0.00")
    if service_id is not None:
        service = db.get(Service, service_id)
        if service is None or service.provider_id != provider.id:
            raise LookupError("Service not found for this provider")
        if amount is None:
            resolved_amount = service.price

    booking = Booking(
        user_id=user.id,
        provider_id=provider.id,
        event_id=event_id,
        service_id=service_id,
        booking_date=booking_date,
        amount=resolved_amount,
        status="pending",
        notes=notes.strip() if notes else None,
    )

    try:
        db.add(booking)
        db.flush()

        log_activity(
            db,
            action_type="booking_created",
            title="New booking received",
            description=f"{user.first_name} {user.last_name} requested a booking with {provider.business_name}.",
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
                message=f"{user.first_name} {user.last_name} requested a booking for {booking_date.isoformat()}.",
                notification_type="booking",
            )
        create_notification(
            db,
            user_id=user.id,
            title="Booking submitted",
            message=f"Your booking request with {provider.business_name} is pending confirmation.",
            notification_type="booking",
        )

        db.commit()
        db.refresh(booking)
        return booking
    except Exception:
        db.rollback()
        raise


def list_bookings_for_user(
    db: Session,
    *,
    user: User,
    roles: list[str],
    status_filter: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Booking], int]:
    stmt = select(Booking)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)

    if not is_staff:
        provider = db.scalar(
            select(VendorProfile).where(VendorProfile.user_id == user.id)
        )
        if provider is not None:
            stmt = stmt.where(
                (Booking.user_id == user.id) | (Booking.provider_id == provider.id)
            )
        else:
            stmt = stmt.where(Booking.user_id == user.id)

    if status_filter:
        stmt = stmt.where(Booking.status == status_filter)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    items = list(
        db.scalars(
            stmt.order_by(Booking.created_at.desc(), Booking.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return items, total


def update_booking_status(
    db: Session,
    *,
    booking: Booking,
    actor: User,
    actor_roles: list[str],
    new_status: str,
    notes: str | None = None,
    reason: str | None = None,
) -> Booking:
    """
    Transition a booking under a PostgreSQL row lock (`FOR UPDATE`) enforcing:
    - Strict lifecycle: pending -> confirmed -> in_progress -> completed (+ cancelled)
    - Direct confirmed -> completed rejected
    - Starting (`in_progress`) allowed at most BOOKING_EARLY_START_MINUTES (15) before slot_start (UTC)
    - Completing (`completed`) allowed from `in_progress` without waiting until slot_end
    - Customer cancellation:
        * allowed anytime when `pending`
        * allowed only strictly before `slot_start` (UTC) when `confirmed`
        * prohibited when `in_progress`
    - Provider/staff cancelling an `in_progress` booking requires a non-empty reason
    - `completed` and `cancelled` are terminal states
    """
    try:
        locked_booking = db.scalar(
            select(Booking)
            .where(Booking.id == booking.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_booking is None:
            raise BookingServiceError(
                "Booking not found",
                status_code=404,
                code="booking_not_found",
            )

        is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in actor_roles)
        provider = db.get(VendorProfile, locked_booking.provider_id)
        is_provider_owner = provider is not None and provider.user_id == actor.id
        is_customer_owner = locked_booking.user_id == actor.id
        is_customer_only = is_customer_owner and not (is_staff or is_provider_owner)

        if not (is_staff or is_provider_owner or is_customer_owner):
            raise BookingServiceError(
                "You do not have permission to update this booking.",
                status_code=403,
                code="forbidden_transition",
            )

        if is_customer_only and new_status != "cancelled":
            raise BookingServiceError(
                "Customers may only cancel their own bookings.",
                status_code=403,
                code="forbidden_transition",
            )

        current_status = locked_booking.status
        allowed = ALLOWED_BOOKING_TRANSITIONS.get(current_status, set())
        if new_status not in allowed:
            if current_status == "confirmed" and new_status == "completed":
                raise BookingServiceError(
                    "Confirmed bookings must be started (in_progress) before they can be completed.",
                    status_code=400,
                    code="invalid_status_transition",
                )
            raise BookingServiceError(
                f"Cannot transition booking from '{current_status}' to '{new_status}'.",
                status_code=400,
                code="invalid_status_transition",
            )

        now_utc = datetime.now(timezone.utc)
        slot_start_utc = to_utc_datetime(locked_booking.slot_start)

        # Start time gate: at most 15 minutes before slot_start (UTC)
        if new_status == "in_progress" and slot_start_utc is not None:
            earliest_start_utc = slot_start_utc - timedelta(
                minutes=BOOKING_EARLY_START_MINUTES
            )
            if now_utc < earliest_start_utc:
                raise BookingServiceError(
                    f"Booking cannot be started more than {BOOKING_EARLY_START_MINUTES} minutes before the scheduled start time.",
                    status_code=400,
                    code="booking_too_early_to_start",
                )

        # Cancellation rules
        clean_reason = (reason or notes or "").strip() if new_status == "cancelled" else ""
        if new_status == "cancelled":
            if is_customer_only:
                if current_status == "in_progress":
                    raise BookingServiceError(
                        "Customers cannot self-cancel an in-progress booking. Please contact the provider or support.",
                        status_code=403,
                        code="customer_cannot_cancel_in_progress",
                    )
                if current_status == "confirmed" and slot_start_utc is not None:
                    if now_utc >= slot_start_utc:
                        raise BookingServiceError(
                            "Confirmed bookings cannot be self-cancelled once the scheduled slot has started.",
                            status_code=400,
                            code="cancellation_window_passed",
                        )
            elif current_status == "in_progress" and not clean_reason:
                raise BookingServiceError(
                    "A non-empty cancellation reason is required when cancelling an in-progress booking.",
                    status_code=400,
                    code="cancellation_reason_required",
                )

        locked_booking.status = new_status
        if new_status == "cancelled" and clean_reason:
            note_line = f"Cancellation reason: {clean_reason}"
            existing_notes = (locked_booking.notes or "").strip()
            locked_booking.notes = (
                f"{existing_notes}\n{note_line}" if existing_notes else note_line
            )
        elif notes is not None:
            locked_booking.notes = notes.strip()

        title = (
            "Booking completed"
            if new_status == "completed"
            else f"Booking {new_status.replace('_', ' ')}"
        )
        provider_name = provider.business_name if provider else "vendor"
        description = f"Booking with {provider_name} is now {new_status.replace('_', ' ')}."
        if new_status == "cancelled" and clean_reason:
            description = f"{description} Reason: {clean_reason}"

        log_activity(
            db,
            action_type=f"booking_{new_status}",
            title=title,
            description=description,
            actor_id=actor.id,
            target_user_id=locked_booking.user_id,
            provider_id=locked_booking.provider_id,
            entity_type="booking",
            entity_id=locked_booking.id,
        )
        if locked_booking.user_id != actor.id:
            create_notification(
                db,
                user_id=locked_booking.user_id,
                title=title,
                message=description,
                notification_type="booking",
            )
        if provider and provider.user_id and provider.user_id != actor.id:
            create_notification(
                db,
                user_id=provider.user_id,
                title=title,
                message=f"Booking for {locked_booking.booking_date.isoformat()} was marked {new_status.replace('_', ' ')}.",
                notification_type="booking",
            )

        db.commit()
        db.refresh(locked_booking)
        return locked_booking
    except Exception:
        db.rollback()
        raise


def create_review(
    db: Session,
    *,
    user_id: UUID,
    provider_id: UUID,
    booking_id: UUID | None,
    rating: int,
    comment: str | None,
) -> Review:
    provider = db.get(VendorProfile, provider_id)
    if provider is None:
        raise LookupError("Service provider not found")

    if booking_id is not None:
        booking = db.get(Booking, booking_id)
        if booking is None or booking.user_id != user_id or booking.provider_id != provider_id:
            raise LookupError("Booking not found for this review")
        existing = db.scalar(select(Review).where(Review.booking_id == booking_id))
        if existing is not None:
            raise ValueError("A review has already been submitted for this booking")

    review = Review(
        user_id=user_id,
        provider_id=provider_id,
        booking_id=booking_id,
        rating=rating,
        comment=comment.strip() if comment else None,
    )
    try:
        db.add(review)
        db.flush()

        avg_val, count_val = db.execute(
            select(func.avg(Review.rating), func.count(Review.id)).where(
                Review.provider_id == provider_id
            )
        ).one()
        provider.rating_avg = Decimal(str(round(float(avg_val or 0), 2)))
        provider.rating_count = int(count_val or 0)

        db.commit()
        db.refresh(review)
        return review
    except Exception:
        db.rollback()
        raise
