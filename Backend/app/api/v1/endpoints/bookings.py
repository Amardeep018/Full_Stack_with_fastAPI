from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role_names
from app.core.constants import (
    BOOKING_STATUS_LABELS,
    ROLE_MODERATOR,
    ROLE_SUPER_ADMIN,
)
from app.database.session import get_db
from app.models.booking import Booking
from app.models.event import Event
from app.models.provider_resource import ProviderResource
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.schemas.booking import (
    BookingCreate,
    BookingResponse,
    BookingStatusUpdate,
    PaginatedBookingsResponse,
)
from app.services.event_booking_service import (
    list_bookings_for_user,
    update_booking_status,
)
from app.services.slot_booking_service import (
    BookingServiceError,
    create_slot_booking_idempotent,
    to_utc_datetime,
)


router = APIRouter(
    prefix="/bookings",
    tags=["Bookings"],
)


def _serialize_bookings_batch(
    db: Session,
    bookings: list[Booking],
) -> list[BookingResponse]:
    """
    Serialize a page of bookings with batched IN-queries to avoid N+1 lookups.
    """
    if not bookings:
        return []

    user_ids = {b.user_id for b in bookings if b.user_id is not None}
    provider_ids = {b.provider_id for b in bookings if b.provider_id is not None}
    resource_ids = {b.resource_id for b in bookings if b.resource_id is not None}
    event_ids = {b.event_id for b in bookings if b.event_id is not None}
    service_ids = {b.service_id for b in bookings if b.service_id is not None}

    customers = (
        {
            u.id: u
            for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()
        }
        if user_ids
        else {}
    )
    providers = (
        {
            p.id: p
            for p in db.scalars(
                select(VendorProfile).where(VendorProfile.id.in_(provider_ids))
            ).all()
        }
        if provider_ids
        else {}
    )
    resources = (
        {
            r.id: r
            for r in db.scalars(
                select(ProviderResource).where(ProviderResource.id.in_(resource_ids))
            ).all()
        }
        if resource_ids
        else {}
    )
    events = (
        {
            e.id: e
            for e in db.scalars(select(Event).where(Event.id.in_(event_ids))).all()
        }
        if event_ids
        else {}
    )
    services = (
        {
            s.id: s
            for s in db.scalars(
                select(Service).where(Service.id.in_(service_ids))
            ).all()
        }
        if service_ids
        else {}
    )

    responses: list[BookingResponse] = []
    for booking in bookings:
        customer = customers.get(booking.user_id)
        provider = providers.get(booking.provider_id)
        resource = resources.get(booking.resource_id) if booking.resource_id else None
        event = events.get(booking.event_id) if booking.event_id else None
        service = services.get(booking.service_id) if booking.service_id else None
        responses.append(
            BookingResponse(
                id=str(booking.id),
                user_id=str(booking.user_id),
                customer_name=(
                    f"{customer.first_name} {customer.last_name}".strip()
                    if customer
                    else None
                ),
                provider_id=str(booking.provider_id),
                provider_name=provider.business_name if provider else None,
                resource_id=str(booking.resource_id) if booking.resource_id else None,
                resource_name=resource.name if resource else None,
                event_id=str(booking.event_id) if booking.event_id else None,
                event_title=event.title if event else None,
                service_id=str(booking.service_id) if booking.service_id else None,
                service_title=service.title if service else None,
                booking_date=booking.booking_date,
                slot_start=to_utc_datetime(booking.slot_start),
                slot_end=to_utc_datetime(booking.slot_end),
                amount=float(booking.amount or 0),
                status=booking.status,
                status_label=BOOKING_STATUS_LABELS.get(
                    booking.status, booking.status.upper()
                ),
                notes=booking.notes,
                created_at=to_utc_datetime(booking.created_at),
                updated_at=to_utc_datetime(booking.updated_at),
            )
        )
    return responses


def _serialize_booking(db: Session, booking: Booking) -> BookingResponse:
    return _serialize_bookings_batch(db, [booking])[0]


def _parse_uuid(value: str, field_name: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_name} format",
            headers={"X-Error-Code": "invalid_uuid"},
        )


def _parse_optional_uuid(value: str | None, field_name: str) -> UUID | None:
    if not value:
        return None
    return _parse_uuid(value, field_name)


@router.get("", response_model=PaginatedBookingsResponse)
def get_bookings(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    bookings, total = list_bookings_for_user(
        db=db,
        user=current_user,
        roles=roles,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return PaginatedBookingsResponse(
        items=_serialize_bookings_batch(db, bookings),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=BookingResponse, status_code=status.HTTP_201_CREATED)
def add_booking(
    payload: BookingCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    provider_uuid = _parse_uuid(payload.provider_id, "providerId")
    service_uuid = _parse_uuid(payload.service_id, "serviceId")
    resource_uuid = _parse_uuid(payload.resource_id, "resourceId")
    event_uuid = _parse_optional_uuid(payload.event_id, "eventId")

    try:
        body, status_code, is_replay = create_slot_booking_idempotent(
            db=db,
            user=current_user,
            idempotency_key=idempotency_key,
            provider_id=provider_uuid,
            service_id=service_uuid,
            resource_id=resource_uuid,
            event_id=event_uuid,
            slot_start=payload.slot_start,
            slot_end=payload.slot_end,
            client_amount=payload.amount,
            notes=payload.notes,
        )
    except BookingServiceError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
            headers={"X-Error-Code": error.code},
        )

    response.status_code = status_code
    if is_replay:
        response.headers["X-Idempotent-Replay"] = "true"
    return body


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
            reason=payload.reason,
        )
    except BookingServiceError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
            headers={"X-Error-Code": error.code},
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
            headers={"X-Error-Code": "forbidden_transition"},
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
            headers={"X-Error-Code": "invalid_status_transition"},
        )
    return _serialize_booking(db, updated)
