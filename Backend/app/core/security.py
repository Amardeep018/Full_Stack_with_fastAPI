from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from uuid import uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import settings


# -----------------------------------------
# Password Hashing - Argon2id
# -----------------------------------------

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """
    Convert a plain password into a secure Argon2id hash.
    """
    return password_hash.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str,
) -> bool:
    """
    Verify the entered password against the stored hash.
    """
    return password_hash.verify(
        plain_password,
        hashed_password,
    )


# -----------------------------------------
# Opaque Token Helpers (Refresh & Reset)
# -----------------------------------------

def generate_opaque_token(nbytes: int = 48) -> str:
    """
    Generate a cryptographically secure URL-safe random token.
    """
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    """
    Return the SHA-256 hex digest of a raw token.
    Only the hash is stored in the database.
    """
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, expected_hash: str) -> bool:
    """
    Constant-time comparison between a raw token's SHA-256 digest and stored hash.
    """
    return secrets.compare_digest(hash_token(raw_token), expected_hash)


# -----------------------------------------
# OTP Generation & HMAC-SHA256 Helpers
# -----------------------------------------

def generate_numeric_otp(digits: int = 6) -> str:
    """
    Generate a cryptographically secure numeric OTP (default: 6 digits).
    """
    upper_bound = 10 ** digits
    return f"{secrets.randbelow(upper_bound):0{digits}d}"


def hash_otp_code(code: str, destination: str, purpose: str) -> str:
    """
    Compute an HMAC-SHA256 digest bound to destination email and OTP purpose.
    Prevents cross-purpose or cross-user reuse even if a hash were exposed.
    """
    normalized = destination.strip().lower()
    message = f"{purpose}:{normalized}:{code}".encode("utf-8")
    key = settings.effective_otp_pepper.encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_otp_hash(
    code: str,
    destination: str,
    purpose: str,
    expected_hash: str,
) -> bool:
    """
    Constant-time verification of a submitted OTP against its stored HMAC digest.
    """
    computed = hash_otp_code(code=code, destination=destination, purpose=purpose)
    return hmac.compare_digest(computed, expected_hash)


def mask_email(email: str) -> str:
    """
    Mask an email address for UI privacy (e.g. 'amardeep@gmail.com' -> 'am***@gmail.com').
    """
    normalized = email.strip().lower()
    if "@" not in normalized:
        return "***"
    local, domain = normalized.split("@", 1)
    if len(local) <= 2:
        masked_local = f"{local[0]}***" if local else "***"
    else:
        masked_local = f"{local[:2]}***"
    return f"{masked_local}@{domain}"


# -----------------------------------------
# JWT Access Token Configuration
# -----------------------------------------

JWT_ISSUER = "wsegvp-api"
JWT_AUDIENCE = "wsegvp-web"


def create_access_token(
    user_id: str,
    role: str,
) -> str:
    """
    Generate a short-lived JWT access token.
    """

    now = datetime.now(timezone.utc)

    expires_at = now + timedelta(
        minutes=settings.access_token_expire_minutes
    )

    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": expires_at,
        "jti": str(uuid4()),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "token_type": "access",
    }

    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict:
    """
    Verify and decode a JWT access token.
    """

    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer=JWT_ISSUER,
        audience=JWT_AUDIENCE,
    )

    if payload.get("token_type") != "access":
        raise jwt.InvalidTokenError("Invalid token type")

    return payload
