from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role_names
from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.database.session import get_db
from app.models.booking import Booking
from app.models.event import Event
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.schemas.booking import (
    BookingCreate,
    BookingResponse,
    BookingStatusUpdate,
)
from app.services.event_booking_service import (
    create_booking,
    list_bookings_for_user,
    update_booking_status,
)


router = APIRouter(
    prefix="/bookings",
    tags=["Bookings"],
)


def _serialize_booking(db: Session, booking: Booking) -> BookingResponse:
    customer = db.get(User, booking.user_id)
    provider = db.get(VendorProfile, booking.provider_id)
    event = db.get(Event, booking.event_id) if booking.event_id else None
    service = db.get(Service, booking.service_id) if booking.service_id else None

    return BookingResponse(
        id=str(booking.id),
        user_id=str(booking.user_id),
        customer_name=(
            f"{customer.first_name} {customer.last_name}".strip()
            if customer
            else None
        ),
        provider_id=str(booking.provider_id),
        provider_name=provider.business_name if provider else None,
        event_id=str(booking.event_id) if booking.event_id else None,
        event_title=event.title if event else None,
        service_id=str(booking.service_id) if booking.service_id else None,
        service_title=service.title if service else None,
        booking_date=booking.booking_date,
        amount=float(booking.amount or 0),
        status=booking.status,
        notes=booking.notes,
        created_at=booking.created_at,
        updated_at=booking.updated_at,
    )


def _parse_optional_uuid(value: str | None, field_name: str) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_name} format",
        )


@router.get("", response_model=list[BookingResponse])
def get_bookings(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    bookings = list_bookings_for_user(
        db=db,
        user=current_user,
        roles=roles,
        status_filter=status_filter,
    )
    return [_serialize_booking(db, booking) for booking in bookings]


@router.post("", response_model=BookingResponse, status_code=status.HTTP_201_CREATED)
def add_booking(
    payload: BookingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    provider_uuid = _parse_optional_uuid(payload.provider_id, "providerId")
    event_uuid = _parse_optional_uuid(payload.event_id, "eventId")
    service_uuid = _parse_optional_uuid(payload.service_id, "serviceId")

    try:
        booking = create_booking(
            db=db,
            user=current_user,
            provider_id=provider_uuid,
            event_id=event_uuid,
            service_id=service_uuid,
            booking_date=payload.booking_date,
            amount=payload.amount,
            notes=payload.notes,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )

    return _serialize_booking(db, booking)


@router.get("/{booking_id}", response_model=BookingResponse)
def get_booking_detail(
    booking_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )
    roles = get_user_role_names(db, current_user.id)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)
    provider = db.get(VendorProfile, booking.provider_id)
    is_provider_owner = provider is not None and provider.user_id == current_user.id
    if not (is_staff or is_provider_owner or booking.user_id == current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this booking",
        )
    return _serialize_booking(db, booking)


@router.patch("/{booking_id}/status", response_model=BookingResponse)
def change_booking_status(
    booking_id: UUID,
    payload: BookingStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )
    roles = get_user_role_names(db, current_user.id)
    try:
        updated = update_booking_status(
            db=db,
            booking=booking,
            actor=current_user,
            actor_roles=roles,
            new_status=payload.status,
            notes=payload.notes,
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    return _serialize_booking(db, updated)
