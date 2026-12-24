from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.session import get_db
from app.models.event import Event
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.event import EventCreate, EventResponse, EventUpdate
from app.services.event_booking_service import create_event, list_user_events


router = APIRouter(
    prefix="/events",
    tags=["Events"],
)


def _serialize_event(event: Event) -> EventResponse:
    return EventResponse(
        id=str(event.id),
        user_id=str(event.user_id),
        title=event.title,
        event_type=event.event_type,
        event_date=event.event_date,
        location=event.location,
        guest_count=event.guest_count,
        budget=float(event.budget or 0),
        notes=event.notes,
        status=event.status,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


@router.get("", response_model=list[EventResponse])
def get_my_events(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    events = list_user_events(db, current_user.id)
    return [_serialize_event(event) for event in events]


@router.post("", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
def add_event(
    payload: EventCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = create_event(
        db=db,
        user_id=current_user.id,
        title=payload.title,
        event_type=payload.event_type,
        event_date=payload.event_date,
        location=payload.location,
        guest_count=payload.guest_count,
        budget=payload.budget,
        notes=payload.notes,
    )
    return _serialize_event(event)


@router.get("/{event_id}", response_model=EventResponse)
def get_event_detail(
    event_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = db.get(Event, event_id)
    if event is None or event.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    return _serialize_event(event)


@router.patch("/{event_id}", response_model=EventResponse)
def update_event(
    event_id: UUID,
    payload: EventUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = db.get(Event, event_id)
    if event is None or event.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        if value is not None:
            setattr(event, key, value)
    db.commit()
    db.refresh(event)
    return _serialize_event(event)


@router.delete("/{event_id}", response_model=MessageResponse)
def delete_event(
    event_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    event = db.get(Event, event_id)
    if event is None or event.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    db.delete(event)
    db.commit()
    return MessageResponse(message="Event deleted successfully")
