from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EventStatusType = Literal["planning", "confirmed", "completed", "cancelled"]


class EventCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    title: str = Field(min_length=2, max_length=150)
    event_type: str = Field(default="Wedding", alias="eventType", min_length=2, max_length=60)
    event_date: date | None = Field(default=None, alias="eventDate")
    location: str | None = Field(default=None, max_length=200)
    guest_count: int = Field(default=0, alias="guestCount", ge=0)
    budget: Decimal = Field(default=Decimal("0.00"), ge=0)
    notes: str | None = Field(default=None, max_length=2000)


class EventUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    title: str | None = Field(default=None, min_length=2, max_length=150)
    event_type: str | None = Field(default=None, alias="eventType", min_length=2, max_length=60)
    event_date: date | None = Field(default=None, alias="eventDate")
    location: str | None = Field(default=None, max_length=200)
    guest_count: int | None = Field(default=None, alias="guestCount", ge=0)
    budget: Decimal | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=2000)
    status: EventStatusType | None = None


class EventResponse(BaseModel):
    id: str
    user_id: str
    title: str
    event_type: str
    event_date: date | None = None
    location: str | None = None
    guest_count: int
    budget: float
    notes: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
