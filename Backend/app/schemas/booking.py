from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BookingStatusType = Literal["pending", "confirmed", "completed", "cancelled"]


class BookingCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    provider_id: str = Field(alias="providerId")
    event_id: str | None = Field(default=None, alias="eventId")
    service_id: str | None = Field(default=None, alias="serviceId")
    booking_date: date = Field(alias="bookingDate")
    amount: Decimal | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=1000)


class BookingStatusUpdate(BaseModel):
    status: BookingStatusType
    notes: str | None = Field(default=None, max_length=1000)


class BookingResponse(BaseModel):
    id: str
    user_id: str
    customer_name: str | None = None
    provider_id: str
    provider_name: str | None = None
    event_id: str | None = None
    event_title: str | None = None
    service_id: str | None = None
    service_title: str | None = None
    booking_date: date
    amount: float
    status: str
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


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
