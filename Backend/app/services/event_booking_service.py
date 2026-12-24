from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import (
    ALLOWED_BOOKING_TRANSITIONS,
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
) -> list[Booking]:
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

    return list(db.scalars(stmt.order_by(Booking.created_at.desc())).all())


def update_booking_status(
    db: Session,
    *,
    booking: Booking,
    actor: User,
    actor_roles: list[str],
    new_status: str,
    notes: str | None = None,
) -> Booking:
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in actor_roles)
    provider = db.get(VendorProfile, booking.provider_id)
    is_provider_owner = provider is not None and provider.user_id == actor.id
    is_customer_owner = booking.user_id == actor.id

    if not (is_staff or is_provider_owner or is_customer_owner):
        raise PermissionError("You do not have permission to update this booking")

    if is_customer_owner and not (is_staff or is_provider_owner) and new_status != "cancelled":
        raise PermissionError("Customers may only cancel their own bookings")

    allowed = ALLOWED_BOOKING_TRANSITIONS.get(booking.status, set())
    if new_status not in allowed:
        raise ValueError(
            f"Cannot transition booking from '{booking.status}' to '{new_status}'"
        )

    booking.status = new_status
    if notes is not None:
        booking.notes = notes.strip()

    try:
        title = (
            "Payment completed"
            if new_status == "completed"
            else f"Booking {new_status}"
        )
        provider_name = provider.business_name if provider else "vendor"
        description = f"Booking with {provider_name} is now {new_status}."

        log_activity(
            db,
            action_type=f"booking_{new_status}",
            title=title,
            description=description,
            actor_id=actor.id,
            target_user_id=booking.user_id,
            provider_id=booking.provider_id,
            entity_type="booking",
            entity_id=booking.id,
        )
        if booking.user_id != actor.id:
            create_notification(
                db,
                user_id=booking.user_id,
                title=title,
                message=description,
                notification_type="booking",
            )
        if provider and provider.user_id and provider.user_id != actor.id:
            create_notification(
                db,
                user_id=provider.user_id,
                title=title,
                message=f"Booking for {booking.booking_date.isoformat()} was marked {new_status}.",
                notification_type="booking",
            )

        db.commit()
        db.refresh(booking)
        return booking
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
