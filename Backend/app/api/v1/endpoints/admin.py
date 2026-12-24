from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_user_role_names, require_roles
from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.database.session import get_db
from app.models.user import User
from app.schemas.admin import (
    AdminUserResponse,
    AdminUserUpdateRequest,
    PaginatedAdminUsersResponse,
)
from app.services.admin_service import (
    list_users,
    serialize_admin_user,
    update_user_account,
)


router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
)


@router.get("/users", response_model=PaginatedAdminUsersResponse)
def get_all_users(
    search: str | None = Query(default=None),
    role: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    users, total = list_users(
        db=db,
        search=search,
        role_filter=role,
        page=page,
        page_size=page_size,
    )
    return PaginatedAdminUsersResponse(
        items=[serialize_admin_user(db, user) for user in users],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/users/{user_id}", response_model=AdminUserResponse)
def get_user_detail(
    user_id: UUID,
    _: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return serialize_admin_user(db, user)


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
def modify_user(
    user_id: UUID,
    payload: AdminUserUpdateRequest,
    actor: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    target_user = db.get(User, user_id)
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    actor_roles = get_user_role_names(db, actor.id)
    try:
        return update_user_account(
            db=db,
            target_user=target_user,
            actor=actor,
            actor_roles=actor_roles,
            is_active=payload.is_active,
            is_verified=payload.is_verified,
            is_suspended=payload.is_suspended,
            roles=payload.roles,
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
