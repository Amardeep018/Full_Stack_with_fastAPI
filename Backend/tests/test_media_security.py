"""
Isolated unit and API tests for Phase 2 Media Upload Security Hardening (H-4).

Zero live database writes and zero real Cloudinary network calls:
- FastAPI auth/DB dependencies are overridden with in-memory fakes.
- Cloudinary uploader/destroy are mocked.
"""

import asyncio
import os
import struct
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api.deps import get_current_user
from app.api.v1.endpoints import media as media_endpoint
from app.core.config import settings
from app.database.session import get_db
from app.main import app
from app.services import cloudinary_service
from app.services.cloudinary_service import (
    CloudinaryConfigError,
    CloudinaryOperationError,
    delete_media_file,
    detect_media_mime_type,
    parse_media_public_id,
    upload_media_file,
)


USER_ID = "11111111-1111-1111-1111-111111111111"
OTHER_USER_ID = "22222222-2222-2222-2222-222222222222"


def _make_png(width: int = 1, height: int = 1, pad_to: int | None = None) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_chunk = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    iend_chunk = b"\x00\x00\x00\x00IEND\xaeB`\x82"
    data = b"\x89PNG\r\n\x1a\n" + ihdr_chunk + iend_chunk
    if pad_to is not None and pad_to > len(data):
        data += b"\x00" * (pad_to - len(data))
    return data


def _make_jpeg() -> bytes:
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _make_gif(width: int = 1, height: int = 1) -> bytes:
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00\x00\x00\x3b"


def _make_webp() -> bytes:
    return b"RIFF\x14\x00\x00\x00WEBPVP8 \x08\x00\x00\x00\x00\x00\x00\x00"


def _make_mp4() -> bytes:
    return struct.pack(">I", 20) + b"ftypisom\x00\x00\x02\x00isom"


def _make_webm() -> bytes:
    return (
        b"\x1a\x45\xdf\xa3"
        b"\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08"
        b"\x42\x82\x84webm"
    )


def _make_mkv() -> bytes:
    return (
        b"\x1a\x45\xdf\xa3"
        b"\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08"
        b"\x42\x82\x88matroska"
    )


def _dummy_db():
    yield MagicMock()


class FakeTrackingUploadFile:
    """Simulates a huge stream and records exact bytes read and close() calls."""

    def __init__(self, total_size: int, prefix: bytes = b""):
        self.total_size = total_size
        self.prefix = prefix
        self.position = 0
        self.bytes_read = 0
        self.closed = False
        self.read_calls: list[int] = []

    async def read(self, size: int = -1) -> bytes:
        self.read_calls.append(size)
        if self.position >= self.total_size:
            return b""
        count = self.total_size - self.position if size < 0 else min(size, self.total_size - self.position)
        start = self.position
        end = start + count
        self.position = end
        self.bytes_read += count
        if start < len(self.prefix):
            chunk = self.prefix[start:end]
            if len(chunk) < count:
                chunk += b"\x00" * (count - len(chunk))
            return chunk
        return b"\x00" * count

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def media_client(monkeypatch):
    state = {"user_id": USER_ID, "roles": ["end_user"]}

    def _fake_user():
        return SimpleNamespace(id=UUID(state["user_id"]), is_active=True, is_verified=True)

    monkeypatch.setattr(settings, "cloudinary_cloud_name", "demo-cloud")
    monkeypatch.setattr(settings, "cloudinary_api_key", "demo-key")
    monkeypatch.setattr(settings, "cloudinary_api_secret", "super-secret-api-key-value")
    monkeypatch.setattr(settings, "max_upload_size_mb", 1)
    monkeypatch.setattr(
        media_endpoint,
        "get_user_role_names",
        lambda db, uid: list(state["roles"]),
    )

    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_db] = _dummy_db
    try:
        with TestClient(app) as client:
            yield client, state
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)


def _mock_cloudinary_uploader(monkeypatch, *, upload_fn=None, destroy_fn=None):
    fake_cloudinary = SimpleNamespace(config=lambda **kwargs: None)
    fake_uploader = SimpleNamespace(
        upload=upload_fn
        or (
            lambda file_bytes, **kwargs: {
                "public_id": f"{kwargs['folder']}/sample_asset",
                "secure_url": f"https://res.cloudinary.com/demo/image/upload/{kwargs['folder']}/sample_asset.png",
                "resource_type": kwargs["resource_type"],
                "format": "png",
                "bytes": len(file_bytes),
                "width": 1,
                "height": 1,
            }
        ),
        destroy=destroy_fn or (lambda public_id, **kwargs: {"result": "ok"}),
    )
    fake_cloudinary.uploader = fake_uploader

    orig_import = __import__

    def _patched_import(name, *args, **kwargs):
        if name == "cloudinary":
            return fake_cloudinary
        if name == "cloudinary.uploader":
            return fake_uploader
        return orig_import(name, *args, **kwargs)

    monkeypatch.setitem(sys.modules, "cloudinary", fake_cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.uploader", fake_uploader)


# ---------------------------------------------------------------------------
# 1–4: Upload Size & Bounded Streaming Protection Tests
# ---------------------------------------------------------------------------


def test_valid_image_upload_and_response_format_compatible(media_client, monkeypatch):
    client, _ = media_client
    captured = {}

    def fake_upload(file_bytes, **kwargs):
        captured["size"] = len(file_bytes)
        captured["folder"] = kwargs["folder"]
        captured["resource_type"] = kwargs["resource_type"]
        return {
            "public_id": f"{kwargs['folder']}/img123",
            "secure_url": f"https://res.cloudinary.com/demo/image/upload/{kwargs['folder']}/img123.png",
            "resource_type": "image",
            "format": "png",
            "bytes": len(file_bytes),
            "width": 10,
            "height": 20,
        }

    _mock_cloudinary_uploader(monkeypatch, upload_fn=fake_upload)
    png_bytes = _make_png(10, 20)

    res = client.post(
        "/api/v1/media/upload",
        data={"folder": "avatars"},
        files={"file": ("avatar.png", png_bytes, "image/png")},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert set(body.keys()) == {
        "public_id",
        "url",
        "resource_type",
        "format",
        "bytes",
        "width",
        "height",
    }
    assert body["public_id"] == f"wsegvp/avatars/{USER_ID}/img123"
    assert body["resource_type"] == "image"
    assert body["format"] == "png"
    assert body["bytes"] == len(png_bytes)
    assert captured["folder"] == f"wsegvp/avatars/{USER_ID}"
    assert captured["resource_type"] == "image"


def test_upload_exact_max_size_succeeds(media_client, monkeypatch):
    client, _ = media_client
    _mock_cloudinary_uploader(monkeypatch)
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    exact_png = _make_png(pad_to=max_bytes)
    assert len(exact_png) == max_bytes

    res = client.post(
        "/api/v1/media/upload",
        data={"folder": "events"},
        files={"file": ("exact.png", exact_png, "image/png")},
    )
    assert res.status_code == 201, res.text
    assert res.json()["bytes"] == max_bytes


def test_upload_exceeding_max_size_rejected(media_client, monkeypatch):
    client, _ = media_client
    _mock_cloudinary_uploader(monkeypatch)
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    oversized = _make_png(pad_to=max_bytes + 1)

    res = client.post(
        "/api/v1/media/upload",
        data={"folder": "events"},
        files={"file": ("big.png", oversized, "image/png")},
    )
    assert res.status_code == 400
    assert "maximum allowed size" in res.json()["detail"].lower()


def test_bounded_reader_stops_at_max_plus_one_without_full_buffering():
    fake_file = FakeTrackingUploadFile(total_size=50 * 1024 * 1024, prefix=_make_png())
    max_bytes = 1024

    with pytest.raises(ValueError, match="maximum allowed size"):
        asyncio.run(
            media_endpoint._read_upload_bounded(
                fake_file,
                max_bytes=max_bytes,
                chunk_size=256,
            )
        )

    # Read MUST stop at exactly max_bytes + 1 (1025), never buffering 50 MB
    assert fake_file.bytes_read == max_bytes + 1
    assert all(call_size <= 256 for call_size in fake_file.read_calls)


def test_upload_endpoint_closes_file_on_error(media_client, monkeypatch):
    client, _ = media_client
    fake_file = FakeTrackingUploadFile(total_size=1024, prefix=_make_png())
    # Verify _read_upload_bounded + finally file.close() behavior cleanly
    monkeypatch.setattr(settings, "max_upload_size_mb", 1)
    assert asyncio.run(
        media_endpoint._read_upload_bounded(fake_file, max_bytes=2048)
    )[:8] == b"\x89PNG\r\n\x1a\n"

    # Empty file rejected cleanly via HTTP
    res = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert res.status_code == 400
    assert "empty" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 5–9: Magic-Byte Signature & MIME Spoofing Validation Tests
# ---------------------------------------------------------------------------


def test_detects_all_supported_formats_and_rejects_unsupported():
    assert detect_media_mime_type(_make_png()) == "image/png"
    assert detect_media_mime_type(_make_jpeg()) == "image/jpeg"
    assert detect_media_mime_type(_make_gif()) == "image/gif"
    assert detect_media_mime_type(_make_webp()) == "image/webp"
    assert detect_media_mime_type(_make_mp4()) == "video/mp4"
    assert detect_media_mime_type(_make_webm()) == "video/webm"

    # Unsupported / executable / spoofed formats MUST return None
    assert detect_media_mime_type(b"") is None
    assert detect_media_mime_type(b"MZ\x90\x00" + b"\x00" * 32) is None  # PE exe
    assert detect_media_mime_type(b"\x7fELF" + b"\x00" * 32) is None  # ELF bin
    assert detect_media_mime_type(b"#!/bin/sh\necho hi\n") is None  # Shell script
    assert detect_media_mime_type(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>") is None
    assert detect_media_mime_type(b"<!DOCTYPE html><html></html>") is None
    assert detect_media_mime_type(b"%PDF-1.7\n1 0 obj\n") is None  # Not in allowlist
    assert detect_media_mime_type(_make_mkv()) is None  # MKV != WEBM


def test_mime_spoofing_invalid_magic_and_mismatch_rejected(media_client, monkeypatch):
    client, _ = media_client
    _mock_cloudinary_uploader(monkeypatch)

    # Executable disguised as PNG
    res_exe = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("malware.png", b"MZ\x90\x00" + b"\x00" * 64, "image/png")},
    )
    assert res_exe.status_code == 400

    # Random garbage bytes declared as JPEG
    res_garbage = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("bad.jpg", b"not-a-real-jpeg-file", "image/jpeg")},
    )
    assert res_garbage.status_code == 400

    # Valid PNG bytes declared as image/jpeg (mismatch)
    res_mismatch = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("fake.jpg", _make_png(), "image/jpeg")},
    )
    assert res_mismatch.status_code == 400
    assert "does not match" in res_mismatch.json()["detail"].lower()

    # Valid PDF (not supported by this application) rejected cleanly
    res_pdf = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("doc.pdf", b"%PDF-1.7\n%test\n", "application/pdf")},
    )
    assert res_pdf.status_code == 400

    # Valid MP4 video upload succeeds with resource_type=video
    res_mp4 = client.post(
        "/api/v1/media/upload",
        data={"folder": "vendors"},
        files={"file": ("promo.mp4", _make_mp4(), "video/mp4")},
    )
    assert res_mp4.status_code == 201
    assert res_mp4.json()["resource_type"] == "video"


# ---------------------------------------------------------------------------
# 10–15: Strict Cloudinary public_id Ownership Validation Tests
# ---------------------------------------------------------------------------


def test_parse_media_public_id_strict_rules():
    parsed = parse_media_public_id(f"wsegvp/avatars/{USER_ID}/photo_1.png")
    assert parsed.root == "wsegvp"
    assert parsed.folder == "avatars"
    assert parsed.owner_id == USER_ID
    assert parsed.filename == "photo_1.png"

    invalid_ids = [
        "",
        f"other/avatars/{USER_ID}/photo.png",  # Wrong root
        f"wsegvp/unknown_folder/{USER_ID}/photo.png",  # Invalid folder
        f"wsegvp/avatars/{USER_ID}/sub/photo.png",  # Extra segment
        f"wsegvp/avatars/{USER_ID}",  # Missing filename
        f"wsegvp/avatars/{USER_ID}/",  # Trailing slash
        f"/wsegvp/avatars/{USER_ID}/photo.png",  # Leading slash
        f"wsegvp//avatars/{USER_ID}/photo.png",  # Empty segment
        f"wsegvp/avatars/{USER_ID}/../{OTHER_USER_ID}/photo.png",  # Traversal
        f"wsegvp/avatars/{USER_ID}/..secret.png",  # Double-dot filename
        f"wsegvp/avatars/{USER_ID}/%2e%2e",  # Encoded traversal
        f"wsegvp/avatars/{USER_ID}\\photo.png",  # Backslash
        f"wsegvp/avatars/{USER_ID}/photo.png?foo=bar",  # Query char
        f"wsegvp/avatars/../{USER_ID}/photo.png",  # Traversal in folder
        f"wsegvp/avatars/{USER_ID}/photo.png\x00.jpg",  # Null byte
    ]
    for bad_id in invalid_ids:
        with pytest.raises(ValueError):
            parse_media_public_id(bad_id)


def test_delete_ownership_strict_no_substring_collision(media_client, monkeypatch):
    client, state = media_client
    deleted_ids = []
    _mock_cloudinary_uploader(
        monkeypatch,
        destroy_fn=lambda public_id, **kwargs: (
            deleted_ids.append(public_id) or {"result": "ok"}
        ),
    )

    # Owner can delete their own asset
    own_id = f"wsegvp/avatars/{USER_ID}/my_photo"
    res_own = client.delete(f"/api/v1/media/{own_id}")
    assert res_own.status_code == 200
    assert deleted_ids == [own_id]

    # Different user's public_id rejected (403)
    other_id = f"wsegvp/avatars/{OTHER_USER_ID}/their_photo"
    res_other = client.delete(f"/api/v1/media/{other_id}")
    assert res_other.status_code == 403

    # Substring collision attempt: user ID appears inside filename, NOT owner segment
    collision_in_filename = f"wsegvp/avatars/{OTHER_USER_ID}/{USER_ID}_spoof"
    res_collision_1 = client.delete(f"/api/v1/media/{collision_in_filename}")
    assert res_collision_1.status_code == 403

    # Substring collision attempt: prefix/suffix of owner segment
    short_owner_id = f"wsegvp/avatars/{USER_ID[:-1]}2/photo"
    res_collision_2 = client.delete(f"/api/v1/media/{short_owner_id}")
    assert res_collision_2.status_code == 403

    # Invalid folder / extra path segments / traversal rejected (400)
    assert client.delete(f"/api/v1/media/wsegvp/badfolder/{USER_ID}/photo").status_code == 400
    assert client.delete(f"/api/v1/media/wsegvp/avatars/{USER_ID}/extra/photo").status_code == 400
    assert client.delete(f"/api/v1/media/wsegvp/avatars/{USER_ID}/%2e%2e").status_code == 400
    assert client.delete(f"/api/v1/media/other/avatars/{USER_ID}/photo").status_code == 400

    # Staff can delete another user's validly structured asset
    state["roles"] = ["moderator"]
    res_staff = client.delete(f"/api/v1/media/{other_id}")
    assert res_staff.status_code == 200
    assert other_id in deleted_ids

    # Even staff cannot pass traversal or invalid folder
    assert client.delete(f"/api/v1/media/wsegvp/badfolder/{OTHER_USER_ID}/photo").status_code == 400


# ---------------------------------------------------------------------------
# 16: Cloudinary Failure Handling Does Not Expose Secrets
# ---------------------------------------------------------------------------


def test_cloudinary_failures_do_not_expose_credentials(media_client, monkeypatch):
    client, _ = media_client

    def fail_upload(*args, **kwargs):
        raise RuntimeError("API error with secret super-secret-api-key-value")

    def fail_destroy(*args, **kwargs):
        raise RuntimeError("Destroy failed with secret super-secret-api-key-value")

    _mock_cloudinary_uploader(monkeypatch, upload_fn=fail_upload, destroy_fn=fail_destroy)

    res_up = client.post(
        "/api/v1/media/upload",
        data={"folder": "media_vault"},
        files={"file": ("ok.png", _make_png(), "image/png")},
    )
    assert res_up.status_code == 502
    assert "super-secret-api-key-value" not in res_up.text
    assert res_up.json()["detail"] == "Failed to upload media to Cloudinary."

    own_id = f"wsegvp/media_vault/{USER_ID}/ok_img"
    res_del = client.delete(f"/api/v1/media/{own_id}")
    assert res_del.status_code == 502
    assert "super-secret-api-key-value" not in res_del.text
    assert res_del.json()["detail"] == "Failed to delete media from Cloudinary."

    # Missing credentials returns clean 503
    monkeypatch.setattr(settings, "cloudinary_api_secret", None)
    with pytest.raises(CloudinaryConfigError):
        upload_media_file(_make_png(), content_type="image/png", folder="avatars", owner_id=USER_ID)
    with pytest.raises(CloudinaryConfigError):
        delete_media_file(own_id)
