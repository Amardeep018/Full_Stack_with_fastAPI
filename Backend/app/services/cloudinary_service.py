import logging

from app.core.config import settings

logger = logging.getLogger("wsegvp.cloudinary")

ALLOWED_IMAGE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
}
ALLOWED_VIDEO_TYPES = {
    "video/mp4",
    "video/webm",
}
ALLOWED_CONTENT_TYPES = ALLOWED_IMAGE_TYPES | ALLOWED_VIDEO_TYPES

ALLOWED_FOLDERS = {
    "avatars",
    "events",
    "vendors",
    "services",
    "media_vault",
}


class CloudinaryConfigError(RuntimeError):
    pass


def _configure_cloudinary():
    if not (
        settings.cloudinary_cloud_name
        and settings.cloudinary_api_key
        and settings.cloudinary_api_secret
    ):
        raise CloudinaryConfigError(
            "Cloudinary credentials are not configured on the server."
        )

    import cloudinary

    cloudinary.config(
        cloud_name=settings.cloudinary_cloud_name,
        api_key=settings.cloudinary_api_key,
        api_secret=settings.cloudinary_api_secret,
        secure=True,
    )
    return cloudinary


def ping_cloudinary() -> dict:
    _configure_cloudinary()
    import cloudinary.api

    return cloudinary.api.ping()


def upload_media_file(
    file_bytes: bytes,
    *,
    content_type: str,
    folder: str = "media_vault",
    owner_id: str | None = None,
) -> dict:
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError(
            "Unsupported file type. Allowed: JPEG, PNG, WEBP, GIF, MP4, WEBM."
        )

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if len(file_bytes) == 0:
        raise ValueError("Uploaded file is empty.")
    if len(file_bytes) > max_bytes:
        raise ValueError(
            f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB."
        )

    safe_folder = folder if folder in ALLOWED_FOLDERS else "media_vault"
    target_folder = f"wsegvp/{safe_folder}"
    if owner_id:
        target_folder = f"{target_folder}/{owner_id}"

    resource_type = "video" if content_type in ALLOWED_VIDEO_TYPES else "image"

    _configure_cloudinary()
    import cloudinary.uploader

    result = cloudinary.uploader.upload(
        file_bytes,
        folder=target_folder,
        resource_type=resource_type,
        unique_filename=True,
        overwrite=False,
    )

    return {
        "public_id": result.get("public_id"),
        "url": result.get("secure_url") or result.get("url"),
        "resource_type": result.get("resource_type", resource_type),
        "format": result.get("format"),
        "bytes": result.get("bytes"),
        "width": result.get("width"),
        "height": result.get("height"),
    }


def delete_media_file(public_id: str, resource_type: str = "image") -> dict:
    _configure_cloudinary()
    import cloudinary.uploader

    return cloudinary.uploader.destroy(
        public_id,
        resource_type=resource_type,
        invalidate=True,
    )
