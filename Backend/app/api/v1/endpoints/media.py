from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel

from app.api.deps import get_current_user, get_user_role_names
from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.database.session import get_db
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.services.cloudinary_service import (
    ALLOWED_FOLDERS,
    CloudinaryConfigError,
    delete_media_file,
    upload_media_file,
)
from sqlalchemy.orm import Session


router = APIRouter(
    prefix="/media",
    tags=["Media Storage"],
)


class MediaUploadResponse(BaseModel):
    public_id: str
    url: str
    resource_type: str
    format: str | None = None
    bytes: int | None = None
    width: int | None = None
    height: int | None = None


@router.post(
    "/upload",
    response_model=MediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_media(
    file: UploadFile = File(...),
    folder: str = Form(default="media_vault"),
    current_user: User = Depends(get_current_user),
):
    """
    Upload an image or video to Cloudinary (authenticated users only).
    """
    if folder not in ALLOWED_FOLDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid folder. Allowed: {', '.join(sorted(ALLOWED_FOLDERS))}",
        )

    file_bytes = await file.read()
    try:
        uploaded = upload_media_file(
            file_bytes,
            content_type=file.content_type or "",
            folder=folder,
            owner_id=str(current_user.id),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )
    except CloudinaryConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to upload media to Cloudinary.",
        )

    return MediaUploadResponse(**uploaded)


@router.delete(
    "/{public_id:path}",
    response_model=MessageResponse,
)
def remove_media(
    public_id: str,
    resource_type: str = Query(default="image", pattern="^(image|video)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Delete a Cloudinary asset owned by the current user (or Moderator/Super Admin).
    """
    roles = get_user_role_names(db, current_user.id)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)
    owner_segment = f"/{current_user.id}/"

    if not is_staff and owner_segment not in public_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own uploaded media.",
        )

    try:
        delete_media_file(public_id=public_id, resource_type=resource_type)
    except CloudinaryConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to delete media from Cloudinary.",
        )

    return MessageResponse(message="Media deleted successfully")
