from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BookingStatusType = Literal[
    "pending",
    "confirmed",
    "in_progress",
    "completed",
    "cancelled",
]


class BookingCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    provider_id: str = Field(alias="providerId")
    service_id: str = Field(alias="serviceId")
    resource_id: str = Field(alias="resourceId")
    event_id: str | None = Field(default=None, alias="eventId")
    slot_start: datetime = Field(alias="slotStart")
    slot_end: datetime = Field(alias="slotEnd")
    # Kept optional solely so any non-null client-supplied amount is rejected explicitly with HTTP 400
    amount: Decimal | None = Field(default=None)
    notes: str | None = Field(default=None, max_length=1000)


class BookingStatusUpdate(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    status: BookingStatusType
    notes: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=500)


class BookingResponse(BaseModel):
    id: str
    user_id: str
    customer_name: str | None = None
    provider_id: str
    provider_name: str | None = None
    resource_id: str | None = None
    resource_name: str | None = None
    event_id: str | None = None
    event_title: str | None = None
    service_id: str | None = None
    service_title: str | None = None
    booking_date: date
    slot_start: datetime | None = None
    slot_end: datetime | None = None
    amount: float
    status: str
    status_label: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class PaginatedBookingsResponse(BaseModel):
    items: list[BookingResponse]
    total: int
    limit: int
    offset: int


class SlotOptionResponse(BaseModel):
    slot_start: str
    slot_end: str
    local_start: str
    local_end: str


class ResourceSlotsResponse(BaseModel):
    resource_id: str
    resource_name: str
    resource_type: str
    slot_interval_minutes: int | None = None
    configured: bool
    error_code: str | None = None
    slots: list[SlotOptionResponse]


class ServiceSlotsResponse(BaseModel):
    provider_id: str
    service_id: str
    date: str
    timezone: str
    duration_minutes: int
    price: float
    resources: list[ResourceSlotsResponse]


class ReviewCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    booking_id: str | None = Field(default=None, alias="bookingId")
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class ReviewResponse(BaseModel):
    id: str
    user_id: str
    user_name: str | None = None
    provider_id: str
    booking_id: str | None = None
    rating: int
    comment: str | None = None
    created_at: datetime
