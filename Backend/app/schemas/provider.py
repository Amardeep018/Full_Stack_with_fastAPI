from datetime import datetime
from decimal import Decimal
import re
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.core.constants import SERVICE_CATEGORIES

PHONE_PATTERN = re.compile(r"^\+?[0-9]{10,15}$")


ServiceCategoryType = Literal[
    "Venue",
    "Catering",
    "Photography",
    "Decoration",
    "Entertainment",
    "Other",
]


class ProviderCategoriesResponse(BaseModel):
    categories: list[str]


class ProviderApplicationCreate(BaseModel):
    """
    Matches Frontend providerSchema.js field names & validations exactly.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    business_name: str = Field(
        alias="businessName",
        min_length=2,
        max_length=100,
    )
    contact_person: str = Field(
        alias="contactPerson",
        min_length=2,
        max_length=80,
    )
    email: EmailStr
    phone: str = Field(min_length=10, max_length=16)
    service_category: ServiceCategoryType = Field(alias="serviceCategory")
    business_location: str = Field(
        alias="businessLocation",
        min_length=3,
        max_length=200,
    )
    business_description: str = Field(
        alias="businessDescription",
        min_length=20,
        max_length=1000,
    )
    terms_accepted: bool = Field(alias="termsAccepted")

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not PHONE_PATTERN.match(value):
            raise ValueError("Please enter a valid phone number.")
        return value

    @field_validator("service_category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        if value not in SERVICE_CATEGORIES:
            raise ValueError("Please select a valid service category.")
        return value

    @model_validator(mode="after")
    def validate_terms(self):
        if not self.terms_accepted:
            raise ValueError("You must accept the Terms & Conditions.")
        return self


class ProviderApplicationResponse(BaseModel):
    id: str
    user_id: str | None = None
    business_name: str
    contact_person: str
    email: EmailStr
    phone: str
    service_category: str
    business_location: str
    business_description: str
    status: str
    email_verified: bool = False
    email_verified_at: datetime | None = None
    terms_accepted_at: datetime
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    masked_email: str | None = None
    verification_required: bool | None = None
    expires_in_seconds: int | None = None
    resend_after_seconds: int | None = None
    email_sent: bool | None = None
    message: str | None = None


class ProviderVerifyEmailRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    otp: str = Field(pattern=r"^\d{6}$")


class ProviderResendOtpRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr


class ProviderResendOtpResponse(BaseModel):
    message: str
    resend_after_seconds: int
    expires_in_seconds: int


class ProviderApplicationReviewRequest(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    decision: Literal["approved", "rejected"]
    rejection_reason: str | None = Field(
        default=None,
        alias="rejectionReason",
        max_length=500,
    )

    @model_validator(mode="after")
    def validate_rejection(self):
        if self.decision == "rejected" and not self.rejection_reason:
            raise ValueError("Rejection reason is required when rejecting an application.")
        return self


class VendorProfileResponse(BaseModel):
    id: str
    user_id: str | None = None
    business_name: str
    contact_person: str
    email: EmailStr
    phone: str
    service_category: str
    business_location: str
    business_description: str
    timezone: str | None = None
    rating_avg: float
    rating_count: int
    is_active: bool
    is_saved: bool = False
    created_at: datetime


class ProviderProfileUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    timezone: str = Field(min_length=1, max_length=64)


class ProviderResourceCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(min_length=2, max_length=100)
    resource_type: str = Field(alias="resourceType", min_length=2, max_length=40)
    description: str | None = Field(default=None, max_length=1000)
    slot_interval_minutes: int | None = Field(
        default=None,
        alias="slotIntervalMinutes",
        gt=0,
    )


class ProviderResourceUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str | None = Field(default=None, min_length=2, max_length=100)
    resource_type: str | None = Field(
        default=None,
        alias="resourceType",
        min_length=2,
        max_length=40,
    )
    description: str | None = Field(default=None, max_length=1000)
    slot_interval_minutes: int | None = Field(
        default=None,
        alias="slotIntervalMinutes",
        gt=0,
    )
    is_active: bool | None = Field(default=None, alias="isActive")


class ProviderResourceResponse(BaseModel):
    id: str
    provider_id: str
    name: str
    resource_type: str
    description: str | None = None
    slot_interval_minutes: int | None = None
    is_default: bool
    is_active: bool
    linked_service_count: int = 0
    active_operating_days: int = 0
    created_at: datetime
    updated_at: datetime


class OperatingHourInput(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    day_of_week: int = Field(alias="dayOfWeek", ge=0, le=6)
    open_time: str = Field(alias="openTime", min_length=5, max_length=8)
    close_time: str = Field(alias="closeTime", min_length=5, max_length=8)
    spans_midnight: bool = Field(default=False, alias="spansMidnight")
    is_active: bool = Field(default=True, alias="isActive")


class OperatingHourResponse(BaseModel):
    id: str
    day_of_week: int
    open_time: str
    close_time: str
    spans_midnight: bool
    is_active: bool


class ResourceAvailabilityUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )

    slot_interval_minutes: int | None = Field(
        default=None,
        alias="slotIntervalMinutes",
        gt=0,
    )
    hours: list[OperatingHourInput]


class ResourceAvailabilityResponse(BaseModel):
    resource_id: str
    timezone: str | None = None
    slot_interval_minutes: int | None = None
    hours: list[OperatingHourResponse]


class BlackoutDateCreate(BaseModel):
    """
    Provider blackout creation strictly requires provider-local wall-clock
    strings so the server always performs authoritative calendar and DST
    validation using the authenticated provider's IANA timezone.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    blackout_start_local: str = Field(
        alias="blackoutStartLocal",
        min_length=1,
        max_length=32,
    )
    blackout_end_local: str = Field(
        alias="blackoutEndLocal",
        min_length=1,
        max_length=32,
    )
    start_fold: int | None = Field(default=None, alias="startFold", ge=0, le=1)
    end_fold: int | None = Field(default=None, alias="endFold", ge=0, le=1)
    reason: str | None = Field(default=None, max_length=200)


class BlackoutDateResponse(BaseModel):
    id: str
    resource_id: str
    blackout_start: datetime
    blackout_end: datetime
    reason: str | None = None
    created_at: datetime


class ServiceCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    title: str = Field(min_length=2, max_length=120)
    category: ServiceCategoryType
    description: str | None = Field(default=None, max_length=1000)
    price: Decimal = Field(ge=0)
    duration_minutes: int | None = Field(
        default=None,
        alias="durationMinutes",
        gt=0,
    )
    resource_ids: list[UUID] = Field(default_factory=list, alias="resourceIds")


class ServiceUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    title: str | None = Field(default=None, min_length=2, max_length=120)
    category: ServiceCategoryType | None = None
    description: str | None = Field(default=None, max_length=1000)
    price: Decimal | None = Field(default=None, ge=0)
    duration_minutes: int | None = Field(
        default=None,
        alias="durationMinutes",
        gt=0,
    )
    resource_ids: list[UUID] | None = Field(default=None, alias="resourceIds")
    is_active: bool | None = Field(default=None, alias="isActive")


class ServiceResponse(BaseModel):
    id: str
    provider_id: str
    title: str
    category: str
    description: str | None = None
    price: float
    duration_minutes: int | None = None
    resource_ids: list[str] = Field(default_factory=list)
    is_bookable: bool = False
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PublicServiceResponse(BaseModel):
    """
    Public catalog representation of a service.
    Omits internal/inactive resource IDs and only represents active, bookable services.
    """

    id: str
    provider_id: str
    title: str
    category: str
    description: str | None = None
    price: float
    duration_minutes: int
    is_bookable: bool = True
    is_active: bool = True
    created_at: datetime
    updated_at: datetime


class PaginatedProviderApplicationsResponse(BaseModel):
    items: list[ProviderApplicationResponse]
    total: int
    page: int
    page_size: int


class PaginatedVendorsResponse(BaseModel):
    items: list[VendorProfileResponse]
    total: int
    page: int
    page_size: int
