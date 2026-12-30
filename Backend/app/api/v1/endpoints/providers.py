from datetime import date, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_current_user_optional,
    get_user_role_names,
    require_roles,
)
from app.core.client_ip import get_client_ip
from app.core.config import settings
from app.core.constants import (
    ROLE_MODERATOR,
    ROLE_SERVICE_PROVIDER,
    ROLE_SUPER_ADMIN,
    SERVICE_CATEGORIES,
)
from app.core.security import mask_email
from app.database.session import get_db
from app.models.provider_application import ProviderApplication
from app.models.provider_resource import ProviderResource
from app.models.resource_blackout_date import ResourceBlackoutDate
from app.models.resource_operating_hour import ResourceOperatingHour
from app.models.review import Review
from app.models.saved_vendor import SavedVendor
from app.models.service import Service
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.schemas.auth import MessageResponse
from app.schemas.booking import ReviewCreate, ReviewResponse, ServiceSlotsResponse
from app.schemas.provider import (
    BlackoutDateCreate,
    BlackoutDateResponse,
    OperatingHourResponse,
    PaginatedProviderApplicationsResponse,
    PaginatedVendorsResponse,
    ProviderApplicationCreate,
    ProviderApplicationResponse,
    ProviderApplicationReviewRequest,
    ProviderCategoriesResponse,
    ProviderProfileUpdate,
    ProviderResendOtpRequest,
    ProviderResendOtpResponse,
    ProviderResourceCreate,
    ProviderResourceResponse,
    ProviderResourceUpdate,
    ProviderVerifyEmailRequest,
    PublicServiceResponse,
    ResourceAvailabilityResponse,
    ResourceAvailabilityUpdate,
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
    VendorProfileResponse,
)
from app.services.event_booking_service import create_review
from app.services.otp_service import OtpCooldownError, OtpError
from app.services.provider_service import (
    create_service,
    delete_service,
    get_provider_profile_by_user,
    list_provider_applications,
    list_provider_services,
    list_saved_vendors,
    list_vendors,
    resend_provider_verification_otp,
    review_provider_application,
    save_vendor,
    submit_provider_application,
    unsave_vendor,
    update_service,
    verify_provider_application_email,
)
from app.services.rate_limit_service import (
    RateLimitExceeded,
    RateLimitUnavailableError,
    hash_rate_limit_identifier,
    rate_limiter,
)
from app.services.resource_service import (
    ResourceServiceError,
    create_provider_resource,
    create_resource_blackout,
    delete_resource_blackout,
    get_provider_resource_detail,
    get_resource_availability,
    get_service_resource_map,
    list_provider_resources,
    list_resource_blackouts,
    replace_resource_availability,
    update_provider_resource,
    update_provider_timezone,
)
from app.services.slot_booking_service import (
    BookingServiceError,
    get_available_slots_for_service,
)


router = APIRouter(
    prefix="/providers",
    tags=["Service Providers"],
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


def _serialize_application(
    app: ProviderApplication,
    message: str | None = None,
    *,
    verification_required: bool | None = None,
    email_sent: bool | None = None,
) -> ProviderApplicationResponse:
    return ProviderApplicationResponse(
        id=str(app.id),
        user_id=str(app.user_id) if app.user_id else None,
        business_name=app.business_name,
        contact_person=app.contact_person,
        email=app.email,
        phone=app.phone,
        service_category=app.service_category,
        business_location=app.business_location,
        business_description=app.business_description,
        status=app.status,
        email_verified=app.email_verified,
        email_verified_at=app.email_verified_at,
        terms_accepted_at=app.terms_accepted_at,
        reviewed_by=str(app.reviewed_by) if app.reviewed_by else None,
        reviewed_at=app.reviewed_at,
        rejection_reason=app.rejection_reason,
        created_at=app.created_at,
        updated_at=app.updated_at,
        masked_email=mask_email(app.email) if verification_required else None,
        verification_required=verification_required,
        expires_in_seconds=(
            settings.otp_expire_minutes * 60 if verification_required else None
        ),
        resend_after_seconds=(
            settings.otp_resend_cooldown_seconds if verification_required else None
        ),
        email_sent=email_sent,
        message=message,
    )


def _serialize_vendor(
    vendor: VendorProfile,
    is_saved: bool = False,
) -> VendorProfileResponse:
    return VendorProfileResponse(
        id=str(vendor.id),
        user_id=str(vendor.user_id) if vendor.user_id else None,
        business_name=vendor.business_name,
        contact_person=vendor.contact_person,
        email=vendor.email,
        phone=vendor.phone,
        service_category=vendor.service_category,
        business_location=vendor.business_location,
        business_description=vendor.business_description,
        timezone=vendor.timezone,
        rating_avg=float(vendor.rating_avg or 0),
        rating_count=int(vendor.rating_count or 0),
        is_active=vendor.is_active,
        is_saved=is_saved,
        created_at=vendor.created_at,
    )


def _serialize_resource(
    resource: ProviderResource,
    *,
    linked_service_count: int = 0,
    active_operating_days: int = 0,
) -> ProviderResourceResponse:
    return ProviderResourceResponse(
        id=str(resource.id),
        provider_id=str(resource.provider_id),
        name=resource.name,
        resource_type=resource.resource_type,
        description=resource.description,
        slot_interval_minutes=resource.slot_interval_minutes,
        is_default=resource.is_default,
        is_active=resource.is_active,
        linked_service_count=linked_service_count,
        active_operating_days=active_operating_days,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


def _serialize_operating_hour(row: ResourceOperatingHour) -> OperatingHourResponse:
    return OperatingHourResponse(
        id=str(row.id),
        day_of_week=row.day_of_week,
        open_time=row.open_time.strftime("%H:%M:%S"),
        close_time=row.close_time.strftime("%H:%M:%S"),
        spans_midnight=row.spans_midnight,
        is_active=row.is_active,
    )


def _to_utc_datetime(value):
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc)
    return value.replace(tzinfo=timezone.utc)


def _serialize_blackout(row: ResourceBlackoutDate) -> BlackoutDateResponse:
    return BlackoutDateResponse(
        id=str(row.id),
        resource_id=str(row.resource_id),
        blackout_start=_to_utc_datetime(row.blackout_start),
        blackout_end=_to_utc_datetime(row.blackout_end),
        reason=row.reason,
        created_at=_to_utc_datetime(row.created_at),
    )


def _serialize_service(
    service: Service,
    *,
    resource_ids: list[UUID] | None = None,
    has_active_resource: bool = False,
) -> ServiceResponse:
    resolved_ids = [str(rid) for rid in (resource_ids or [])]
    is_bookable = bool(
        service.is_active
        and service.duration_minutes is not None
        and service.duration_minutes > 0
        and has_active_resource
    )
    return ServiceResponse(
        id=str(service.id),
        provider_id=str(service.provider_id),
        title=service.title,
        category=service.category,
        description=service.description,
        price=float(service.price),
        duration_minutes=service.duration_minutes,
        resource_ids=resolved_ids,
        is_bookable=is_bookable,
        is_active=service.is_active,
        created_at=_to_utc_datetime(service.created_at),
        updated_at=_to_utc_datetime(service.updated_at),
    )


def _serialize_services(db: Session, services: list[Service]) -> list[ServiceResponse]:
    if not services:
        return []
    resource_map, has_active_map = get_service_resource_map(
        db, [s.id for s in services]
    )
    return [
        _serialize_service(
            s,
            resource_ids=resource_map.get(s.id, []),
            has_active_resource=has_active_map.get(s.id, False),
        )
        for s in services
    ]


def _raise_resource_http_error(error: ResourceServiceError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail=error.message,
        headers={"X-Error-Code": error.code},
    )


# -----------------------------------------
# Categories
# -----------------------------------------

@router.get("/categories", response_model=ProviderCategoriesResponse)
def get_categories():
    return ProviderCategoriesResponse(categories=list(SERVICE_CATEGORIES))


# -----------------------------------------
# Provider Applications (ProviderRegisterPage)
# -----------------------------------------

@router.post(
    "/applications",
    response_model=ProviderApplicationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_provider_application(
    payload: ProviderApplicationCreate,
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"prov_otp_gen:ip:{client_ip}",
        max_requests=settings.otp_generate_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"prov_otp_gen:email:{email_key}",
        max_requests=settings.otp_generate_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        application, email_sent = submit_provider_application(
            db=db,
            business_name=payload.business_name,
            contact_person=payload.contact_person,
            email=normalized_email,
            phone=payload.phone,
            service_category=payload.service_category,
            business_location=payload.business_location,
            business_description=payload.business_description,
            applicant_user_id=current_user.id if current_user else None,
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

    return _serialize_application(
        application,
        verification_required=True,
        email_sent=email_sent,
        message=(
            "Application saved! Enter the 6-digit verification code sent to your business email."
            if email_sent
            else "Application saved, but we could not send the verification email. Please use Resend OTP."
        ),
    )


@router.post(
    "/applications/verify-email",
    response_model=ProviderApplicationResponse,
)
def verify_provider_email(
    payload: ProviderVerifyEmailRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"prov_otp_verify:ip:{client_ip}",
        max_requests=settings.otp_verify_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"prov_otp_verify:email:{email_key}",
        max_requests=settings.otp_verify_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        application = verify_provider_application_email(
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

    return _serialize_application(
        application,
        message="Business email verified! Your application is now pending Moderator/Admin approval.",
    )


@router.post(
    "/applications/resend-verification",
    response_model=ProviderResendOtpResponse,
)
def resend_provider_otp(
    payload: ProviderResendOtpRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    normalized_email = str(payload.email).strip().lower()
    client_ip = get_client_ip(request)
    email_key = hash_rate_limit_identifier(normalized_email)

    _check_rate_limit(
        f"prov_otp_gen:ip:{client_ip}",
        max_requests=settings.otp_generate_rate_limit * 2,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )
    _check_rate_limit(
        f"prov_otp_gen:email:{email_key}",
        max_requests=settings.otp_generate_rate_limit,
        window_seconds=settings.otp_rate_limit_window_seconds,
    )

    try:
        resend_provider_verification_otp(db=db, email=normalized_email)
    except OtpCooldownError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=error.message,
            headers={
                "X-Error-Code": error.code,
                "Retry-After": str(error.retry_after_seconds),
            },
        )

    return ProviderResendOtpResponse(
        message="If an unverified pending application exists for this email, a new verification code has been sent.",
        resend_after_seconds=settings.otp_resend_cooldown_seconds,
        expires_in_seconds=settings.otp_expire_minutes * 60,
    )


@router.get(
    "/applications",
    response_model=PaginatedProviderApplicationsResponse,
)
def get_provider_applications(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    items, total = list_provider_applications(
        db=db,
        status_filter=status_filter,
        category_filter=category,
        search=search,
        page=page,
        page_size=page_size,
    )
    return PaginatedProviderApplicationsResponse(
        items=[_serialize_application(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/applications/{application_id}",
    response_model=ProviderApplicationResponse,
)
def get_provider_application(
    application_id: UUID,
    _: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    application = db.get(ProviderApplication, application_id)
    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider application not found",
        )
    return _serialize_application(application)


@router.patch(
    "/applications/{application_id}/review",
    response_model=ProviderApplicationResponse,
)
def review_application(
    application_id: UUID,
    payload: ProviderApplicationReviewRequest,
    reviewer: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        application = review_provider_application(
            db=db,
            application_id=application_id,
            reviewer_id=reviewer.id,
            decision=payload.decision,
            rejection_reason=payload.rejection_reason,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )

    return _serialize_application(
        application,
        message=f"Application {payload.decision} successfully.",
    )


# -----------------------------------------
# Provider Own Profile & Saved Vendors
# -----------------------------------------

@router.get("/me/profile", response_model=VendorProfileResponse)
def get_my_provider_profile(
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    provider = get_provider_profile_by_user(db, current_user.id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No vendor profile linked to this account yet",
        )
    return _serialize_vendor(provider)


@router.patch("/me/profile", response_model=VendorProfileResponse)
def update_my_provider_profile(
    payload: ProviderProfileUpdate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        provider = update_provider_timezone(
            db,
            user_id=current_user.id,
            tz_name=payload.timezone,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return _serialize_vendor(provider)


# -----------------------------------------
# Provider Resource Management & Availability
# -----------------------------------------

@router.get("/me/resources", response_model=list[ProviderResourceResponse])
def get_my_resources(
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        resources, service_counts, day_counts = list_provider_resources(
            db,
            user_id=current_user.id,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return [
        _serialize_resource(
            res,
            linked_service_count=service_counts.get(res.id, 0),
            active_operating_days=day_counts.get(res.id, 0),
        )
        for res in resources
    ]


@router.post(
    "/me/resources",
    response_model=ProviderResourceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_my_resource(
    payload: ProviderResourceCreate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        resource = create_provider_resource(
            db,
            user_id=current_user.id,
            name=payload.name,
            resource_type=payload.resource_type,
            description=payload.description,
            slot_interval_minutes=payload.slot_interval_minutes,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return _serialize_resource(resource)


@router.get(
    "/me/resources/{resource_id}",
    response_model=ProviderResourceResponse,
)
def get_my_resource(
    resource_id: UUID,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        resource, svc_count, day_count = get_provider_resource_detail(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return _serialize_resource(
        resource,
        linked_service_count=svc_count,
        active_operating_days=day_count,
    )


@router.patch(
    "/me/resources/{resource_id}",
    response_model=ProviderResourceResponse,
)
def edit_my_resource(
    resource_id: UUID,
    payload: ProviderResourceUpdate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        resource, svc_count, day_count = update_provider_resource(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return _serialize_resource(
        resource,
        linked_service_count=svc_count,
        active_operating_days=day_count,
    )


@router.get(
    "/me/resources/{resource_id}/availability",
    response_model=ResourceAvailabilityResponse,
)
def get_my_resource_availability(
    resource_id: UUID,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        provider, resource, hours = get_resource_availability(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return ResourceAvailabilityResponse(
        resource_id=str(resource.id),
        timezone=provider.timezone,
        slot_interval_minutes=resource.slot_interval_minutes,
        hours=[_serialize_operating_hour(row) for row in hours],
    )


@router.put(
    "/me/resources/{resource_id}/availability",
    response_model=ResourceAvailabilityResponse,
)
def save_my_resource_availability(
    resource_id: UUID,
    payload: ResourceAvailabilityUpdate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        provider, resource, hours = replace_resource_availability(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
            slot_interval_provided=("slot_interval_minutes" in payload.model_fields_set),
            slot_interval_minutes=payload.slot_interval_minutes,
            raw_hours=[row.model_dump() for row in payload.hours],
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return ResourceAvailabilityResponse(
        resource_id=str(resource.id),
        timezone=provider.timezone,
        slot_interval_minutes=resource.slot_interval_minutes,
        hours=[_serialize_operating_hour(row) for row in hours],
    )


@router.get(
    "/me/resources/{resource_id}/blackouts",
    response_model=list[BlackoutDateResponse],
)
def get_my_resource_blackouts(
    resource_id: UUID,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        rows = list_resource_blackouts(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return [_serialize_blackout(row) for row in rows]


@router.post(
    "/me/resources/{resource_id}/blackouts",
    response_model=BlackoutDateResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_my_resource_blackout(
    resource_id: UUID,
    payload: BlackoutDateCreate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        row = create_resource_blackout(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
            blackout_start_local=payload.blackout_start_local,
            blackout_end_local=payload.blackout_end_local,
            start_fold=payload.start_fold,
            end_fold=payload.end_fold,
            reason=payload.reason,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return _serialize_blackout(row)


@router.delete(
    "/me/resources/{resource_id}/blackouts/{blackout_id}",
    response_model=MessageResponse,
)
def remove_my_resource_blackout(
    resource_id: UUID,
    blackout_id: UUID,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    try:
        delete_resource_blackout(
            db,
            user_id=current_user.id,
            resource_id=resource_id,
            blackout_id=blackout_id,
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    return MessageResponse(message="Blackout period removed successfully")


@router.get("/me/services", response_model=list[ServiceResponse])
def get_my_services(
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    provider = get_provider_profile_by_user(db, current_user.id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No vendor profile linked to this account yet",
            headers={"X-Error-Code": "provider_not_found"},
        )
    services = list_provider_services(db, provider.id)
    return _serialize_services(db, services)


@router.get("/me/saved", response_model=list[VendorProfileResponse])
def get_saved_vendors(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    vendors = list_saved_vendors(db, current_user.id)
    return [_serialize_vendor(vendor, is_saved=True) for vendor in vendors]


# -----------------------------------------
# Provider Services CRUD
# -----------------------------------------

@router.post(
    "/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_service(
    payload: ServiceCreate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    provider = get_provider_profile_by_user(db, current_user.id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vendor profile not found for this account",
        )
    roles = get_user_role_names(db, current_user.id)
    try:
        service = create_service(
            db=db,
            provider=provider,
            title=payload.title,
            category=payload.category,
            description=payload.description,
            price=payload.price,
            duration_minutes=payload.duration_minutes,
            resource_ids=payload.resource_ids,
            actor_id=current_user.id,
            is_super_admin=(ROLE_SUPER_ADMIN in roles),
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    return _serialize_services(db, [service])[0]


@router.patch("/services/{service_id}", response_model=ServiceResponse)
def edit_service(
    service_id: UUID,
    payload: ServiceUpdate,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    roles = get_user_role_names(db, current_user.id)
    try:
        updated = update_service(
            db=db,
            service=service,
            updates=payload.model_dump(exclude_unset=True),
            actor_id=current_user.id,
            is_super_admin=(ROLE_SUPER_ADMIN in roles),
        )
    except ResourceServiceError as error:
        _raise_resource_http_error(error)
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    return _serialize_services(db, [updated])[0]


@router.delete("/services/{service_id}", response_model=MessageResponse)
def remove_service(
    service_id: UUID,
    current_user: User = Depends(
        require_roles(ROLE_SERVICE_PROVIDER, ROLE_SUPER_ADMIN)
    ),
    db: Session = Depends(get_db),
):
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    roles = get_user_role_names(db, current_user.id)
    try:
        delete_service(
            db=db,
            service=service,
            actor_id=current_user.id,
            is_super_admin=(ROLE_SUPER_ADMIN in roles),
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    return MessageResponse(message="Service deleted successfully")


# -----------------------------------------
# Approved Vendor Catalog & Details
# -----------------------------------------

@router.get("", response_model=PaginatedVendorsResponse)
def get_vendors(
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    items, saved_ids, total = list_vendors(
        db=db,
        category=category,
        search=search,
        current_user_id=current_user.id if current_user else None,
        page=page,
        page_size=page_size,
    )
    return PaginatedVendorsResponse(
        items=[
            _serialize_vendor(item, is_saved=item.id in saved_ids)
            for item in items
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{provider_id}", response_model=VendorProfileResponse)
def get_vendor_detail(
    provider_id: UUID,
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    vendor = db.get(VendorProfile, provider_id)
    if vendor is None or not vendor.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vendor not found",
        )
    is_saved = False
    if current_user is not None:
        is_saved = (
            db.get(SavedVendor, (current_user.id, vendor.id)) is not None
        )
    return _serialize_vendor(vendor, is_saved=is_saved)


@router.get("/{provider_id}/services", response_model=list[PublicServiceResponse])
def get_vendor_services(
    provider_id: UUID,
    db: Session = Depends(get_db),
):
    vendor = db.get(VendorProfile, provider_id)
    if vendor is None or not vendor.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vendor not found",
        )
    services = list(
        db.scalars(
            select(Service)
            .where(
                Service.provider_id == provider_id,
                Service.is_active.is_(True),
                Service.duration_minutes.is_not(None),
                Service.duration_minutes > 0,
            )
            .order_by(Service.created_at.desc())
        ).all()
    )
    if not services:
        return []
    _, has_active_map = get_service_resource_map(db, [s.id for s in services])
    return [
        PublicServiceResponse(
            id=str(s.id),
            provider_id=str(s.provider_id),
            title=s.title,
            category=s.category,
            description=s.description,
            price=float(s.price),
            duration_minutes=int(s.duration_minutes),
            is_bookable=True,
            is_active=True,
            created_at=_to_utc_datetime(s.created_at),
            updated_at=_to_utc_datetime(s.updated_at),
        )
        for s in services
        if has_active_map.get(s.id, False)
    ]


@router.get(
    "/{provider_id}/services/{service_id}/slots",
    response_model=ServiceSlotsResponse,
)
def get_service_available_slots(
    provider_id: UUID,
    service_id: UUID,
    target_date: date = Query(..., alias="date"),
    resource_id: UUID | None = Query(default=None, alias="resourceId"),
    db: Session = Depends(get_db),
):
    try:
        return get_available_slots_for_service(
            db,
            provider_id=provider_id,
            service_id=service_id,
            target_date=target_date,
            resource_id=resource_id,
        )
    except BookingServiceError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
            headers={"X-Error-Code": error.code},
        )


@router.post("/{provider_id}/save", response_model=MessageResponse)
def bookmark_vendor(
    provider_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        save_vendor(db=db, user_id=current_user.id, provider_id=provider_id)
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    return MessageResponse(message="Vendor saved successfully")


@router.delete("/{provider_id}/save", response_model=MessageResponse)
def unbookmark_vendor(
    provider_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    unsave_vendor(db=db, user_id=current_user.id, provider_id=provider_id)
    return MessageResponse(message="Vendor removed from saved list")


@router.post(
    "/{provider_id}/reviews",
    response_model=ReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_vendor_review(
    provider_id: UUID,
    payload: ReviewCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    booking_uuid: UUID | None = None
    if payload.booking_id:
        try:
            booking_uuid = UUID(payload.booking_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid bookingId format",
            )
    try:
        review = create_review(
            db=db,
            user_id=current_user.id,
            provider_id=provider_id,
            booking_id=booking_uuid,
            rating=payload.rating,
            comment=payload.comment,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        )

    return ReviewResponse(
        id=str(review.id),
        user_id=str(review.user_id),
        user_name=f"{current_user.first_name} {current_user.last_name}".strip(),
        provider_id=str(review.provider_id),
        booking_id=str(review.booking_id) if review.booking_id else None,
        rating=review.rating,
        comment=review.comment,
        created_at=review.created_at,
    )


@router.get("/{provider_id}/reviews", response_model=list[ReviewResponse])
def list_vendor_reviews(
    provider_id: UUID,
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Review, User.first_name, User.last_name)
        .join(User, User.id == Review.user_id)
        .where(Review.provider_id == provider_id)
        .order_by(Review.created_at.desc())
    ).all()
    return [
        ReviewResponse(
            id=str(review.id),
            user_id=str(review.user_id),
            user_name=f"{first} {last}".strip(),
            provider_id=str(review.provider_id),
            booking_id=str(review.booking_id) if review.booking_id else None,
            rating=review.rating,
            comment=review.comment,
            created_at=review.created_at,
        )
        for review, first, last in rows
    ]
