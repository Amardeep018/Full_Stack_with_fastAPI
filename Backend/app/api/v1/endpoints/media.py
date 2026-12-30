import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role_names
from app.core.config import settings
from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.database.session import get_db
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.services.cloudinary_service import (
    ALLOWED_CONTENT_TYPES,
    ALLOWED_FOLDERS,
    CloudinaryConfigError,
    CloudinaryOperationError,
    delete_media_file,
    normalize_content_type,
    parse_media_public_id,
    upload_media_file,
)

logger = logging.getLogger("wsegvp.media")

UPLOAD_READ_CHUNK_SIZE = 64 * 1024  # 64 KiB bounded stream read chunks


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


async def _read_upload_bounded(
    upload_file: UploadFile,
    *,
    max_bytes: int,
    chunk_size: int = UPLOAD_READ_CHUNK_SIZE,
) -> bytes:
    """
    Read an UploadFile incrementally in bounded chunks and stop immediately once
    max_bytes + 1 bytes have been encountered so oversized payloads cannot
    exhaust server memory.
    """
    buffer = bytearray()
    limit = max_bytes + 1

    while True:
        remaining = limit - len(buffer)
        if remaining <= 0:
            raise ValueError(
                f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB."
            )
        chunk = await upload_file.read(min(chunk_size, remaining))
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            buffer.clear()
            raise ValueError(
                f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB."
            )

    if not buffer:
        raise ValueError("Uploaded file is empty.")

    return bytes(buffer)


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
    Upload a validated image or video to Cloudinary (authenticated users only).
    """
    try:
        if folder not in ALLOWED_FOLDERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid folder. Allowed: {', '.join(sorted(ALLOWED_FOLDERS))}",
            )

        declared_mime = normalize_content_type(file.content_type)
        if declared_mime not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported file type. Allowed: JPEG, PNG, WEBP, GIF, MP4, WEBM.",
            )

        max_bytes = settings.max_upload_size_mb * 1024 * 1024
        file_bytes = await _read_upload_bounded(file, max_bytes=max_bytes)

        uploaded = upload_media_file(
            file_bytes,
            content_type=declared_mime,
            folder=folder,
            owner_id=str(current_user.id),
        )
    except HTTPException:
        raise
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
    except CloudinaryOperationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        )
    except Exception as exc:
        logger.error("Unexpected media upload failure (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to upload media to Cloudinary.",
        )
    finally:
        await file.close()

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
    try:
        parsed = parse_media_public_id(public_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )

    roles = get_user_role_names(db, current_user.id)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)

    if not is_staff and parsed.owner_id != str(current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own uploaded media.",
        )

    try:
        delete_media_file(public_id=parsed.full, resource_type=resource_type)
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
    except CloudinaryOperationError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        )
    except Exception as exc:
        logger.error("Unexpected media delete failure (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to delete media from Cloudinary.",
        )

    return MessageResponse(message="Media deleted successfully")
