from datetime import datetime
from decimal import Decimal
import re
from typing import Literal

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
    rating_avg: float
    rating_count: int
    is_active: bool
    is_saved: bool = False
    created_at: datetime


class ServiceCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    title: str = Field(min_length=2, max_length=120)
    category: ServiceCategoryType
    description: str | None = Field(default=None, max_length=1000)
    price: Decimal = Field(ge=0)


class ServiceUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    title: str | None = Field(default=None, min_length=2, max_length=120)
    category: ServiceCategoryType | None = None
    description: str | None = Field(default=None, max_length=1000)
    price: Decimal | None = Field(default=None, ge=0)
    is_active: bool | None = Field(default=None, alias="isActive")


class ServiceResponse(BaseModel):
    id: str
    provider_id: str
    title: str
    category: str
    description: str | None = None
    price: float
    is_active: bool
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
