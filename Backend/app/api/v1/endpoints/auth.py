from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.client_ip import get_client_ip
from app.core.config import settings
from app.core.security import mask_email
from app.database.session import get_db
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    CustomerRegisterRequest,
    CustomerRegisterResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    ResendVerificationRequest,
    ResendVerificationResponse,
    ResetPasswordRequest,
    UpdateProfileRequest,
    UserProfileResponse,
    VerifyEmailOtpRequest,
)
from app.services.auth_service import (
    EmailNotVerifiedError,
    build_user_profile,
    change_user_password,
    login_user,
    register_customer,
    request_password_reset,
    resend_registration_otp,
    reset_password_with_token,
    revoke_all_user_sessions,
    revoke_refresh_session,
    rotate_refresh_session,
    update_user_profile,
    verify_registration_email,
)
from app.services.otp_service import OtpCooldownError, OtpError
from app.services.rate_limit_service import (
    RateLimitExceeded,
    RateLimitUnavailableError,
    hash_rate_limit_identifier,
    rate_limiter,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def _check_rate_limit(key: str, max_requests: int, window_seconds: int) -> None:
    try:
        rate_limiter.check(
            key,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
    except RateLimitExceeded as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
            headers={
                "Retry-After": str(error.retry_after_seconds),
                "X-Error-Code": "rate_limit_exceeded",
            },
        )
    except RateLimitUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
            headers={
                "Retry-After": str(settings.redis_retry_cooldown_seconds),
                "X-Error-Code": "rate_limiter_unavailable",
            },
        )


def _set_refresh_cookie(response: Response, raw_token: str, expires_at: datetime) -> None:
    max_age = max(int((expires_at - datetime.now(timezone.utc)).total_seconds()), 0)
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=max_age,
        path="/api/v1/auth",
        domain=settings.cookie_domain or None,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path="/api/v1/auth",
        domain=settings.cookie_domain or None,
    )


@router.post(
    "/register",
    response_model=CustomerRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: CustomerRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Register a new customer account and send a 6-digit email verification OTP.
    """
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"otp_gen:ip:{client_ip}",
        max_requests=settings.otp_generate_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"otp_gen:email:{email_key}",
        max_requests=settings.otp_generate_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        user, email_sent = register_customer(
            db=db,
            first_name=payload.first_name,
            last_name=payload.last_name,
            email=normalized_email,
            password=payload.password,
        )

        return CustomerRegisterResponse(
            id=str(user.id),
            first_name=user.first_name,
            last_name=user.last_name,
            email=user.email,
            masked_email=mask_email(user.email),
            verification_required=True,
            expires_in_seconds=settings.otp_expire_minutes * 60,
            resend_after_seconds=settings.otp_resend_cooldown_seconds,
            email_sent=email_sent,
            message=(
                "Registration successful! Enter the 6-digit verification code sent to your email."
                if email_sent
                else "Account created, but we could not send the verification email. Please use Resend OTP."
            ),
        )
    except OtpError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
            headers={"X-Error-Code": error.code},
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        )
    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Registration service is not configured",
        )


@router.post(
    "/verify-email",
    response_model=MessageResponse,
)
def verify_email(
    payload: VerifyEmailOtpRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Verify a customer's 6-digit registration OTP and mark their email verified.
    """
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"otp_verify:ip:{client_ip}",
        max_requests=settings.otp_verify_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"otp_verify:email:{email_key}",
        max_requests=settings.otp_verify_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        verify_registration_email(
            db=db,
            email=normalized_email,
            otp_code=payload.otp,
        )
    except OtpError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
            headers={"X-Error-Code": error.code},
        )

    return MessageResponse(
        message="Email verified successfully! You can now sign in to your account."
    )


@router.post(
    "/resend-verification",
    response_model=ResendVerificationResponse,
)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Resend a 6-digit registration OTP. Uses enumeration-safe responses for unknown emails
    and enforces a 60-second cooldown on active unverified accounts.
    """
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"otp_gen:ip:{client_ip}",
        max_requests=settings.otp_generate_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"otp_gen:email:{email_key}",
        max_requests=settings.otp_generate_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        resend_registration_otp(db=db, email=normalized_email)
    except OtpCooldownError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=error.message,
            headers={
                "X-Error-Code": error.code,
                "Retry-After": str(error.retry_after_seconds),
            },
        )

    return ResendVerificationResponse(
        message="If an unverified account exists for this email, a new verification code has been sent.",
        resend_after_seconds=settings.otp_resend_cooldown_seconds,
        expires_in_seconds=settings.otp_expire_minutes * 60,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Authenticate user, set HttpOnly refresh cookie, and return access token + profile.
    """
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"login:ip:{client_ip}",
        max_requests=settings.login_ip_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"login:email:{email_key}",
        max_requests=settings.login_email_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )

    try:
        access_token, refresh_token, refresh_expires_at, profile = login_user(
            db=db,
            email=normalized_email,
            password=payload.password,
            remember_me=payload.remember_me,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        )
    except EmailNotVerifiedError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
            headers={"X-Error-Code": "email_not_verified"},
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )

    _set_refresh_cookie(response, refresh_token, refresh_expires_at)

    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        user=profile,
    )


@router.post(
    "/refresh",
    response_model=LoginResponse,
)
def refresh_session(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Rotate HttpOnly refresh token cookie and issue a fresh JWT access token.
    """
    client_ip = get_client_ip(request)
    _check_rate_limit(
        f"refresh:ip:{client_ip}",
        max_requests=settings.refresh_ip_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )

    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session not found",
        )

    try:
        access_token, new_refresh_token, new_expires_at, profile = (
            rotate_refresh_session(db=db, raw_refresh_token=raw_token)
        )
    except ValueError as error:
        _clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        )
    except PermissionError as error:
        _clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )

    _set_refresh_cookie(response, new_refresh_token, new_expires_at)

    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        user=profile,
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Revoke the current refresh session and clear the cookie.
    """
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    revoke_refresh_session(db=db, raw_refresh_token=raw_token)
    _clear_refresh_cookie(response)
    return MessageResponse(message="Logged out successfully")


@router.post(
    "/logout-all",
    response_model=MessageResponse,
)
def logout_all(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Revoke all active refresh sessions for the authenticated user.
    """
    revoke_all_user_sessions(db=db, user_id=current_user.id)
    db.commit()
    _clear_refresh_cookie(response)
    return MessageResponse(message="Signed out from all devices")


@router.get(
    "/me",
    response_model=UserProfileResponse,
)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Return the currently authenticated user's profile, role, and permissions.
    """
    return build_user_profile(db, current_user)


@router.patch(
    "/me",
    response_model=UserProfileResponse,
)
def update_me(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Update the authenticated user's basic profile details.
    """
    return update_user_profile(
        db=db,
        user=current_user,
        first_name=payload.first_name,
        last_name=payload.last_name,
    )


@router.post(
    "/change-password",
    response_model=MessageResponse,
)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Change password for the currently authenticated user and revoke existing sessions.
    """
    try:
        change_user_password(
            db=db,
            user=current_user,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )

    _clear_refresh_cookie(response)
    return MessageResponse(message="Password changed successfully. Please sign in again.")


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Initiate a password reset flow. Always returns a generic response to avoid email enumeration.
    """
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"forgot_pw:ip:{client_ip}",
        max_requests=settings.forgot_password_ip_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"forgot_pw:email:{email_key}",
        max_requests=settings.forgot_password_email_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )

    request_password_reset(db=db, email=normalized_email)
    return MessageResponse(
        message="If an account exists with this email, a password reset link has been sent."
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Complete password reset using a valid single-use reset token.
    """
    client_ip = get_client_ip(request)
    token_key = hash_rate_limit_identifier(payload.token)

    _check_rate_limit(
        f"reset_pw:ip:{client_ip}",
        max_requests=settings.reset_password_ip_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"reset_pw:token:{token_key}",
        max_requests=settings.reset_password_token_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )

    try:
        reset_password_with_token(
            db=db,
            raw_token=payload.token,
            new_password=payload.password,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )

    return MessageResponse(message="Password has been reset successfully. You can now log in.")
