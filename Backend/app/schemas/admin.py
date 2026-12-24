from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class AdminUserResponse(BaseModel):
    id: str
    first_name: str
    last_name: str
    name: str
    email: EmailStr
    role: str
    role_key: str
    roles: list[str]
    is_active: bool
    is_verified: bool
    is_suspended: bool
    created_at: datetime


class PaginatedAdminUsersResponse(BaseModel):
    items: list[AdminUserResponse]
    total: int
    page: int
    page_size: int


class AdminUserUpdateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    is_active: bool | None = Field(default=None, alias="isActive")
    is_verified: bool | None = Field(default=None, alias="isVerified")
    is_suspended: bool | None = Field(default=None, alias="isSuspended")
    roles: list[str] | None = None
