from dataclasses import dataclass
import logging
import re
import struct

from app.core.config import settings

logger = logging.getLogger("wsegvp.cloudinary")

ROOT_FOLDER = "wsegvp"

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

ALLOWED_RESOURCE_TYPES = {"image", "video"}

_JPEG_VALID_MARKERS = frozenset(
    {
        0xC0, 0xC1, 0xC2,
        0xDB, 0xDD,
        0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7,
        0xE8, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEE, 0xEF,
        0xFE,
    }
)
_WEBP_CHUNK_FOURCCS = frozenset({b"VP8 ", b"VP8L", b"VP8X"})
_MP4_VALID_BRANDS = frozenset(
    {
        b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6",
        b"mp41", b"mp42", b"M4V ", b"avc1", b"f4v ", b"dash",
        b"MSNV", b"NDAS", b"NDSC", b"NDSH", b"NDSM", b"NDSP",
        b"NDSS", b"NDXC", b"NDXH", b"NDXM", b"NDXP", b"NDXS",
    }
)

_SAFE_OWNER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class CloudinaryConfigError(RuntimeError):
    pass


class CloudinaryOperationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ParsedPublicId:
    root: str
    folder: str
    owner_id: str
    filename: str

    @property
    def full(self) -> str:
        return f"{self.root}/{self.folder}/{self.owner_id}/{self.filename}"


def normalize_content_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def detect_media_mime_type(file_bytes: bytes) -> str | None:
    """
    Inspect actual binary magic bytes/headers to detect supported media formats.
    Returns None for empty, malformed, executable, or unsupported content.
    """
    length = len(file_bytes)
    if length == 0:
        return None

    # PNG: 8-byte signature + valid 13-byte IHDR chunk with positive dimensions
    if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        if length >= 24 and file_bytes[12:16] == b"IHDR":
            ihdr_len = struct.unpack(">I", file_bytes[8:12])[0]
            width, height = struct.unpack(">II", file_bytes[16:24])
            if ihdr_len == 13 and width > 0 and height > 0:
                return "image/png"
        return None

    # JPEG: SOI (FF D8 FF) + valid JPEG segment marker
    if length >= 12 and file_bytes[:3] == b"\xff\xd8\xff":
        if file_bytes[3] in _JPEG_VALID_MARKERS:
            return "image/jpeg"
        return None

    # GIF: GIF87a / GIF89a + positive logical screen dimensions
    if length >= 10 and file_bytes[:6] in (b"GIF87a", b"GIF89a"):
        width, height = struct.unpack("<HH", file_bytes[6:10])
        if width > 0 and height > 0:
            return "image/gif"
        return None

    # WEBP: RIFF....WEBP + valid VP8/VP8L/VP8X chunk header when present
    if length >= 16 and file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        if file_bytes[12:16] in _WEBP_CHUNK_FOURCCS:
            return "image/webp"
        return None

    # MP4: ISO Base Media ftyp box with valid MP4 major brand
    if length >= 12 and file_bytes[4:8] == b"ftyp":
        box_size = struct.unpack(">I", file_bytes[:4])[0]
        major_brand = file_bytes[8:12]
        if (box_size == 1 or box_size >= 12) and major_brand in _MP4_VALID_BRANDS:
            return "video/mp4"
        return None

    # WEBM: EBML header containing explicit "webm" DocType (rejects generic MKV)
    if length >= 16 and file_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        header_window = file_bytes[:64]
        doctype_pos = header_window.find(b"\x42\x82")
        if doctype_pos != -1 and doctype_pos + 3 < len(header_window):
            doctype_size = header_window[doctype_pos + 2] & 0x7F
            doctype_start = doctype_pos + 3
            doctype = header_window[doctype_start : doctype_start + doctype_size]
            if doctype == b"webm":
                return "video/webm"
        return None

    return None


def validate_media_content(file_bytes: bytes, content_type: str) -> str:
    """
    Validate declared Content-Type, file size bounds, and actual binary magic bytes.
    Returns the verified canonical MIME type.
    """
    declared_mime = normalize_content_type(content_type)
    if declared_mime not in ALLOWED_CONTENT_TYPES:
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

    detected_mime = detect_media_mime_type(file_bytes)
    if detected_mime is None:
        raise ValueError(
            "Invalid or unsupported file content. Allowed: JPEG, PNG, WEBP, GIF, MP4, WEBM."
        )

    if detected_mime != declared_mime:
        raise ValueError(
            f"File content ({detected_mime}) does not match declared Content-Type ({declared_mime})."
        )

    return detected_mime


def parse_media_public_id(public_id: str) -> ParsedPublicId:
    """
    Strictly parse and validate a Cloudinary public_id against:
        wsegvp/<allowed_folder>/<owner_id>/<filename>

    Rejects traversal tokens, percent-encoding, backslashes, extra/missing path
    segments, unknown folders, and malformed identifiers.
    """
    if not isinstance(public_id, str) or not public_id:
        raise ValueError("Invalid media public_id.")

    if public_id != public_id.strip():
        raise ValueError("Invalid media public_id.")

    if any(ch in public_id for ch in ("\x00", "\\", "?", "#", "%")):
        raise ValueError("Invalid media public_id.")

    if public_id.startswith("/") or public_id.endswith("/") or "//" in public_id:
        raise ValueError("Invalid media public_id.")

    parts = public_id.split("/")
    if len(parts) != 4:
        raise ValueError("Invalid media public_id structure.")

    root, folder, owner_id, filename = parts

    if root != ROOT_FOLDER:
        raise ValueError("Invalid media root folder.")

    if folder not in ALLOWED_FOLDERS:
        raise ValueError(
            f"Invalid folder. Allowed: {', '.join(sorted(ALLOWED_FOLDERS))}"
        )

    if not _SAFE_OWNER_RE.fullmatch(owner_id) or owner_id in (".", ".."):
        raise ValueError("Invalid media owner segment.")

    if (
        filename in (".", "..")
        or ".." in filename
        or filename.endswith(".")
        or not _SAFE_FILENAME_RE.fullmatch(filename)
    ):
        raise ValueError("Invalid media filename segment.")

    return ParsedPublicId(
        root=root,
        folder=folder,
        owner_id=owner_id,
        filename=filename,
    )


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
    verified_mime = validate_media_content(file_bytes, content_type)

    if folder not in ALLOWED_FOLDERS:
        raise ValueError(
            f"Invalid folder. Allowed: {', '.join(sorted(ALLOWED_FOLDERS))}"
        )

    target_folder = f"{ROOT_FOLDER}/{folder}"
    if owner_id is not None:
        normalized_owner = str(owner_id).strip()
        if not _SAFE_OWNER_RE.fullmatch(normalized_owner) or normalized_owner in (".", ".."):
            raise ValueError("Invalid media owner identifier.")
        target_folder = f"{target_folder}/{normalized_owner}"

    resource_type = "video" if verified_mime in ALLOWED_VIDEO_TYPES else "image"

    _configure_cloudinary()
    import cloudinary.uploader

    try:
        result = cloudinary.uploader.upload(
            file_bytes,
            folder=target_folder,
            resource_type=resource_type,
            unique_filename=True,
            overwrite=False,
        )
    except Exception as exc:
        logger.error("Cloudinary upload failed (%s).", type(exc).__name__)
        raise CloudinaryOperationError(
            "Failed to upload media to Cloudinary."
        ) from None

    public_id = result.get("public_id") if isinstance(result, dict) else None
    secure_url = (
        (result.get("secure_url") or result.get("url"))
        if isinstance(result, dict)
        else None
    )
    if not public_id or not secure_url:
        logger.error("Cloudinary upload returned an incomplete response.")
        raise CloudinaryOperationError(
            "Failed to upload media to Cloudinary."
        )

    return {
        "public_id": public_id,
        "url": secure_url,
        "resource_type": result.get("resource_type", resource_type),
        "format": result.get("format"),
        "bytes": result.get("bytes"),
        "width": result.get("width"),
        "height": result.get("height"),
    }


def delete_media_file(public_id: str, resource_type: str = "image") -> dict:
    parsed = parse_media_public_id(public_id)
    if resource_type not in ALLOWED_RESOURCE_TYPES:
        raise ValueError("Invalid resource_type. Allowed: image, video.")

    _configure_cloudinary()
    import cloudinary.uploader

    try:
        return cloudinary.uploader.destroy(
            parsed.full,
            resource_type=resource_type,
            invalidate=True,
        )
    except Exception as exc:
        logger.error("Cloudinary delete failed (%s).", type(exc).__name__)
        raise CloudinaryOperationError(
            "Failed to delete media from Cloudinary."
        ) from None
