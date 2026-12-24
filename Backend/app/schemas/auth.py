from datetime import datetime
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)


# -----------------------------------------
# Common Response Schemas
# -----------------------------------------

class MessageResponse(BaseModel):
    message: str


# -----------------------------------------
# User Profile Schema
# -----------------------------------------

class UserProfileResponse(BaseModel):
    id: str
    first_name: str
    last_name: str
    name: str
    email: EmailStr
    role: str
    role_key: str
    roles: list[str]
    permissions: list[str]
    is_active: bool
    is_verified: bool
    is_suspended: bool
    created_at: datetime | None = None


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    first_name: str | None = Field(default=None, alias="firstName", min_length=2, max_length=100)
    last_name: str | None = Field(default=None, alias="lastName", min_length=2, max_length=100)


# -----------------------------------------
# Customer Registration Schemas
# -----------------------------------------

class CustomerRegisterRequest(BaseModel):
    """
    Validate customer registration data (matches Frontend registerSchema.js).
    """

    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    first_name: str = Field(
        alias="firstName",
        min_length=2,
        max_length=50,
    )

    last_name: str = Field(
        alias="lastName",
        min_length=2,
        max_length=50,
    )

    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=128,
    )

    confirm_password: str = Field(
        alias="confirmPassword",
        min_length=8,
        max_length=128,
    )

    terms_accepted: bool = Field(
        alias="termsAccepted",
    )

    @model_validator(mode="after")
    def validate_registration(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")

        if not self.terms_accepted:
            raise ValueError(
                "You must accept the terms and conditions"
            )

        return self


class CustomerRegisterResponse(BaseModel):
    """
    Safe response returned after customer registration.
    """

    id: str
    first_name: str
    last_name: str
    email: EmailStr
    masked_email: str
    verification_required: bool = True
    expires_in_seconds: int
    resend_after_seconds: int
    email_sent: bool = True
    message: str


class VerifyEmailOtpRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    otp: str = Field(pattern=r"^\d{6}$")


class ResendVerificationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr


class ResendVerificationResponse(BaseModel):
    message: str
    resend_after_seconds: int
    expires_in_seconds: int


# -----------------------------------------
# Login & Token Schemas
# -----------------------------------------

class LoginRequest(BaseModel):
    """
    Validate user login credentials (matches Frontend loginSchema.js).
    """

    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=128,
    )

    remember_me: bool = Field(
        default=False,
        alias="rememberMe",
    )


class LoginResponse(BaseModel):
    """
    Response returned after successful login or token refresh.
    """

    access_token: str
    token_type: str = "bearer"
    user: UserProfileResponse


# -----------------------------------------
# Forgot / Reset / Change Password Schemas
# -----------------------------------------

class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    token: str = Field(min_length=16, max_length=256)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str | None = Field(
        default=None,
        alias="confirmPassword",
        min_length=8,
        max_length=128,
    )

    @model_validator(mode="after")
    def validate_passwords(self):
        if self.confirm_password is not None and self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
    )

    current_password: str = Field(
        alias="currentPassword",
        min_length=8,
        max_length=128,
    )
    new_password: str = Field(
        alias="newPassword",
        min_length=8,
        max_length=128,
    )
    confirm_password: str | None = Field(
        default=None,
        alias="confirmPassword",
        min_length=8,
        max_length=128,
    )

    @model_validator(mode="after")
    def validate_change(self):
        if self.confirm_password is not None and self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match")
        if self.current_password == self.new_password:
            raise ValueError("New password must be different from current password")
        return self


# Keep generic alias type unused? No, clean export
__all__ = [
    "Any",
    "MessageResponse",
    "UserProfileResponse",
    "UpdateProfileRequest",
    "CustomerRegisterRequest",
    "CustomerRegisterResponse",
    "VerifyEmailOtpRequest",
    "ResendVerificationRequest",
    "ResendVerificationResponse",
    "LoginRequest",
    "LoginResponse",
    "ForgotPasswordRequest",
    "ResetPasswordRequest",
    "ChangePasswordRequest",
]
