from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import OTP_PURPOSE_PROVIDER_EMAIL, ROLE_SERVICE_PROVIDER
from app.core.email import (
    send_provider_application_verified_email,
    send_provider_otp_email,
)
from app.models.associations import user_roles
from app.models.provider_application import ProviderApplication
from app.models.role import Role
from app.models.saved_vendor import SavedVendor
from app.models.service import Service
from app.models.service_resource import ServiceResource
from app.models.user import User
from app.models.vendor_profile import VendorProfile
from app.services.activity_service import (
    create_notification,
    log_activity,
    notify_staff,
)
from app.services.otp_service import (
    OtpError,
    issue_otp_challenge,
    verify_otp_challenge,
)
from app.services.resource_service import (
    ensure_default_resource,
    lock_provider_resources_for_service,
    sync_service_resources,
    validate_active_or_existing_resources,
)


def submit_provider_application(
    db: Session,
    *,
    business_name: str,
    contact_person: str,
    email: str,
    phone: str,
    service_category: str,
    business_location: str,
    business_description: str,
    applicant_user_id: UUID | None = None,
) -> tuple[ProviderApplication, bool]:
    normalized_email = email.strip().lower()

    existing_active = db.scalar(
        select(ProviderApplication).where(
            ProviderApplication.email == normalized_email,
            ProviderApplication.status.in_(["pending", "approved"]),
        )
    )
    if existing_active is not None:
        if existing_active.status == "approved":
            raise ValueError("A service provider account with this email is already approved.")
        if not existing_active.email_verified:
            raise OtpError(
                "A pending application for this email is awaiting email verification. Please verify your email or request a new OTP.",
                status_code=409,
                code="email_unverified_exists",
            )
        raise ValueError("A pending application for this email is already under review.")

    linked_user_id = applicant_user_id
    if linked_user_id is None:
        matching_user = db.scalar(
            select(User).where(User.email == normalized_email)
        )
        if matching_user is not None:
            linked_user_id = matching_user.id

    application = ProviderApplication(
        user_id=linked_user_id,
        business_name=business_name.strip(),
        contact_person=contact_person.strip(),
        email=normalized_email,
        phone=phone.strip(),
        service_category=service_category,
        business_location=business_location.strip(),
        business_description=business_description.strip(),
        status="pending",
        email_verified=False,
        terms_accepted_at=datetime.now(timezone.utc),
    )

    try:
        db.add(application)
        db.flush()

        raw_otp, _ = issue_otp_challenge(
            db,
            destination=normalized_email,
            purpose=OTP_PURPOSE_PROVIDER_EMAIL,
            user_id=linked_user_id,
            enforce_cooldown=False,
        )

        log_activity(
            db,
            action_type="provider_application_submitted",
            title="New provider application",
            description=f"{application.business_name} ({application.service_category}) submitted an application (pending email verification).",
            actor_id=linked_user_id,
            target_user_id=linked_user_id,
            entity_type="provider_application",
            entity_id=application.id,
        )

        db.commit()
        db.refresh(application)
    except Exception:
        db.rollback()
        raise

    email_sent = send_provider_otp_email(
        to_email=application.email,
        contact_person=application.contact_person,
        business_name=application.business_name,
        otp_code=raw_otp,
        expires_minutes=settings.otp_expire_minutes,
    )
    return application, email_sent


def verify_provider_application_email(
    db: Session,
    *,
    email: str,
    otp_code: str,
) -> ProviderApplication:
    """
    Verify email ownership for a pending provider application.
    Strictly keeps status='pending' — Moderator/Super Admin approval is separate.
    """
    normalized_email = email.strip().lower()
    application = db.scalar(
        select(ProviderApplication)
        .where(
            ProviderApplication.email == normalized_email,
            ProviderApplication.status == "pending",
        )
        .order_by(ProviderApplication.created_at.desc())
        .limit(1)
    )
    if application is None:
        raise OtpError(
            "Invalid verification request. Please check your email and code.",
            status_code=400,
            code="otp_invalid",
        )

    if application.email_verified:
        return application

    verify_otp_challenge(
        db,
        destination=normalized_email,
        purpose=OTP_PURPOSE_PROVIDER_EMAIL,
        code=otp_code,
        user_id=application.user_id,
    )

    now = datetime.now(timezone.utc)
    application.email_verified = True
    application.email_verified_at = now

    log_activity(
        db,
        action_type="provider_email_verified",
        title="Provider email verified",
        description=f"{application.business_name} verified their business email and is now awaiting approval.",
        actor_id=application.user_id,
        target_user_id=application.user_id,
        entity_type="provider_application",
        entity_id=application.id,
    )
    notify_staff(
        db,
        title="Verified provider application awaiting review",
        message=f"{application.business_name} ({application.service_category}) verified their email and is ready for review.",
        notification_type="verification",
    )

    db.commit()
    db.refresh(application)

    send_provider_application_verified_email(
        to_email=application.email,
        contact_person=application.contact_person,
        business_name=application.business_name,
    )
    return application


def resend_provider_verification_otp(
    db: Session,
    *,
    email: str,
) -> bool:
    """
    Re-issue provider email OTP for an unverified pending application.
    Returns False silently if unknown/already verified (enumeration-safe).
    """
    normalized_email = email.strip().lower()
    application = db.scalar(
        select(ProviderApplication)
        .where(
            ProviderApplication.email == normalized_email,
            ProviderApplication.status == "pending",
            ProviderApplication.email_verified.is_(False),
        )
        .order_by(ProviderApplication.created_at.desc())
        .limit(1)
    )
    if application is None:
        return False

    try:
        raw_otp, _ = issue_otp_challenge(
            db,
            destination=normalized_email,
            purpose=OTP_PURPOSE_PROVIDER_EMAIL,
            user_id=application.user_id,
            enforce_cooldown=True,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return send_provider_otp_email(
        to_email=application.email,
        contact_person=application.contact_person,
        business_name=application.business_name,
        otp_code=raw_otp,
        expires_minutes=settings.otp_expire_minutes,
    )


def list_provider_applications(
    db: Session,
    *,
    status_filter: str | None = None,
    category_filter: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[ProviderApplication], int]:
    stmt = select(ProviderApplication)

    if status_filter:
        stmt = stmt.where(ProviderApplication.status == status_filter)
    if category_filter:
        stmt = stmt.where(ProviderApplication.service_category == category_filter)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ProviderApplication.business_name.ilike(pattern),
                ProviderApplication.contact_person.ilike(pattern),
                ProviderApplication.email.ilike(pattern),
                ProviderApplication.business_location.ilike(pattern),
            )
        )

    total = db.scalar(
        select(func.count()).select_from(stmt.subquery())
    ) or 0

    items = list(
        db.scalars(
            stmt.order_by(ProviderApplication.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return items, total


def review_provider_application(
    db: Session,
    *,
    application_id: UUID,
    reviewer_id: UUID,
    decision: str,
    rejection_reason: str | None = None,
) -> ProviderApplication:
    try:
        application = db.scalar(
            select(ProviderApplication)
            .where(ProviderApplication.id == application_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if application is None:
            raise LookupError("Provider application not found")

        if application.status != "pending":
            raise ValueError(f"Application has already been {application.status}")

        if decision == "approved" and not application.email_verified:
            raise ValueError(
                "Cannot approve a provider application before its email address is verified."
            )

        now = datetime.now(timezone.utc)
        application.status = decision
        application.reviewed_by = reviewer_id
        application.reviewed_at = now
        application.rejection_reason = rejection_reason.strip() if rejection_reason else None

        provider_profile_id: UUID | None = None

        if decision == "approved":
            # Ensure linked user gets service_provider role when account exists
            linked_user = None
            if application.user_id is not None:
                linked_user = db.get(User, application.user_id)
            if linked_user is None:
                linked_user = db.scalar(
                    select(User).where(User.email == application.email)
                )
                if linked_user is not None:
                    application.user_id = linked_user.id

            if linked_user is not None:
                provider_role = db.scalar(
                    select(Role).where(Role.name == ROLE_SERVICE_PROVIDER)
                )
                if provider_role is not None:
                    existing_assignment = db.execute(
                        select(user_roles.c.user_id).where(
                            user_roles.c.user_id == linked_user.id,
                            user_roles.c.role_id == provider_role.id,
                        )
                    ).first()
                    if existing_assignment is None:
                        db.execute(
                            user_roles.insert().values(
                                user_id=linked_user.id,
                                role_id=provider_role.id,
                            )
                        )

            existing_profile = db.scalar(
                select(VendorProfile).where(
                    VendorProfile.application_id == application.id
                )
            )
            if existing_profile is None and linked_user is not None:
                existing_profile = db.scalar(
                    select(VendorProfile).where(
                        VendorProfile.user_id == linked_user.id
                    )
                )

            if existing_profile is None:
                profile = VendorProfile(
                    user_id=linked_user.id if linked_user else None,
                    application_id=application.id,
                    business_name=application.business_name,
                    contact_person=application.contact_person,
                    email=application.email,
                    phone=application.phone,
                    service_category=application.service_category,
                    business_location=application.business_location,
                    business_description=application.business_description,
                    is_active=True,
                )
                db.add(profile)
                db.flush()
                ensure_default_resource(db, profile)
                provider_profile_id = profile.id
            else:
                ensure_default_resource(db, existing_profile)
                provider_profile_id = existing_profile.id

            if linked_user is not None:
                create_notification(
                    db,
                    user_id=linked_user.id,
                    title="Provider application approved",
                    message=f"Congratulations! {application.business_name} is now live on WSEGVP.",
                    notification_type="verification",
                )
        else:
            if application.user_id is not None:
                create_notification(
                    db,
                    user_id=application.user_id,
                    title="Provider application update",
                    message=f"Your application for {application.business_name} was rejected: {application.rejection_reason}",
                    notification_type="verification",
                )

        log_activity(
            db,
            action_type=f"provider_application_{decision}",
            title="Provider verification updated",
            description=f"{application.business_name} application was {decision}.",
            actor_id=reviewer_id,
            target_user_id=application.user_id,
            provider_id=provider_profile_id,
            entity_type="provider_application",
            entity_id=application.id,
        )

        db.commit()
        db.refresh(application)
        return application
    except Exception:
        db.rollback()
        raise


def list_vendors(
    db: Session,
    *,
    category: str | None = None,
    search: str | None = None,
    current_user_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[VendorProfile], set[UUID], int]:
    stmt = select(VendorProfile).where(VendorProfile.is_active.is_(True))

    if category:
        stmt = stmt.where(VendorProfile.service_category == category)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                VendorProfile.business_name.ilike(pattern),
                VendorProfile.business_location.ilike(pattern),
                VendorProfile.business_description.ilike(pattern),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(
        db.scalars(
            stmt.order_by(VendorProfile.rating_avg.desc(), VendorProfile.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )

    saved_ids: set[UUID] = set()
    if current_user_id is not None and items:
        vendor_ids = [item.id for item in items]
        rows = db.scalars(
            select(SavedVendor.provider_id).where(
                SavedVendor.user_id == current_user_id,
                SavedVendor.provider_id.in_(vendor_ids),
            )
        ).all()
        saved_ids = set(rows)

    return items, saved_ids, total


def get_provider_profile_by_user(db: Session, user_id: UUID) -> VendorProfile | None:
    return db.scalar(
        select(VendorProfile).where(VendorProfile.user_id == user_id)
    )


def save_vendor(db: Session, user_id: UUID, provider_id: UUID) -> None:
    vendor = db.get(VendorProfile, provider_id)
    if vendor is None or not vendor.is_active:
        raise LookupError("Vendor not found")

    existing = db.get(SavedVendor, (user_id, provider_id))
    if existing is None:
        db.add(SavedVendor(user_id=user_id, provider_id=provider_id))
        db.commit()


def unsave_vendor(db: Session, user_id: UUID, provider_id: UUID) -> None:
    existing = db.get(SavedVendor, (user_id, provider_id))
    if existing is not None:
        db.delete(existing)
        db.commit()


def list_saved_vendors(db: Session, user_id: UUID) -> list[VendorProfile]:
    return list(
        db.scalars(
            select(VendorProfile)
            .join(SavedVendor, SavedVendor.provider_id == VendorProfile.id)
            .where(SavedVendor.user_id == user_id)
            .order_by(SavedVendor.created_at.desc())
        ).all()
    )


def list_provider_services(db: Session, provider_id: UUID) -> list[Service]:
    return list(
        db.scalars(
            select(Service)
            .where(Service.provider_id == provider_id)
            .order_by(Service.created_at.desc())
        ).all()
    )


def create_service(
    db: Session,
    *,
    provider: VendorProfile,
    title: str,
    category: str,
    description: str | None,
    price: Decimal,
    duration_minutes: int | None = None,
    resource_ids: list[UUID] | None = None,
    actor_id: UUID | None = None,
    is_super_admin: bool = False,
) -> Service:
    try:
        # Global lock order: vendor_profiles (FOR SHARE) -> provider_resources (FOR SHARE, id ASC) -> services
        locked_provider = db.scalar(
            select(VendorProfile)
            .where(VendorProfile.id == provider.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if locked_provider is None:
            raise LookupError("Vendor profile not found")

        if actor_id is not None and not is_super_admin and locked_provider.user_id != actor_id:
            raise PermissionError("You can only create services for your own provider profile")

        validated_ids: list[UUID] = []
        if resource_ids:
            locked_resources = lock_provider_resources_for_service(
                db,
                provider_id=locked_provider.id,
                requested_resource_ids=resource_ids,
            )
            validated_ids = validate_active_or_existing_resources(
                locked_resources,
                existing_resource_ids=set(),
            )

        service = Service(
            provider_id=locked_provider.id,
            title=title.strip(),
            category=category,
            description=description.strip() if description else None,
            price=price,
            duration_minutes=duration_minutes,
            is_active=True,
        )
        db.add(service)
        db.flush()

        if validated_ids:
            sync_service_resources(
                db,
                provider_id=locked_provider.id,
                service=service,
                requested_resource_ids=validated_ids,
                existing_resource_ids=set(),
                already_validated_ids=validated_ids,
            )

        log_activity(
            db,
            action_type="service_created",
            title="New service listed",
            description=f"{locked_provider.business_name} added service '{service.title}'.",
            actor_id=locked_provider.user_id,
            provider_id=locked_provider.id,
            entity_type="service",
            entity_id=service.id,
        )
        db.commit()
        db.refresh(service)
        return service
    except Exception:
        db.rollback()
        raise


def update_service(
    db: Session,
    *,
    service: Service,
    updates: dict,
    actor_id: UUID | None = None,
    is_super_admin: bool = False,
) -> Service:
    resource_ids_provided = "resource_ids" in updates
    requested_resource_ids = updates.pop("resource_ids", None)

    try:
        # Global lock order: vendor_profiles (FOR SHARE) -> provider_resources (FOR SHARE, id ASC)
        # -> services (FOR UPDATE) -> read/write service_resources
        locked_provider = db.scalar(
            select(VendorProfile)
            .where(VendorProfile.id == service.provider_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if not is_super_admin and actor_id is not None and (
            locked_provider is None or locked_provider.user_id != actor_id
        ):
            raise PermissionError("You can only modify your own services")
        if locked_provider is None:
            raise LookupError("Vendor profile not found")

        locked_resources = None
        if resource_ids_provided:
            locked_resources = lock_provider_resources_for_service(
                db,
                provider_id=locked_provider.id,
                requested_resource_ids=requested_resource_ids or [],
            )

        locked_service = db.scalar(
            select(Service)
            .where(Service.id == service.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_service is None:
            raise LookupError("Service not found")
        if locked_service.provider_id != locked_provider.id:
            raise PermissionError("Service ownership changed during update. Please retry.")

        if locked_resources is not None:
            # Read FRESH assignments AFTER holding services FOR UPDATE
            fresh_existing_ids = set(
                db.scalars(
                    select(ServiceResource.resource_id).where(
                        ServiceResource.service_id == locked_service.id
                    )
                ).all()
            )
            validated_ids = validate_active_or_existing_resources(
                locked_resources,
                existing_resource_ids=fresh_existing_ids,
            )
            sync_service_resources(
                db,
                provider_id=locked_service.provider_id,
                service=locked_service,
                requested_resource_ids=validated_ids,
                existing_resource_ids=fresh_existing_ids,
                already_validated_ids=validated_ids,
            )

        for key, value in updates.items():
            if key in ("description", "duration_minutes"):
                if key == "description":
                    setattr(locked_service, key, value.strip() if value else None)
                else:
                    setattr(locked_service, key, value)
            elif value is not None:
                setattr(
                    locked_service,
                    key,
                    value.strip() if isinstance(value, str) else value,
                )

        db.commit()
        db.refresh(locked_service)
        return locked_service
    except Exception:
        db.rollback()
        raise


def delete_service(
    db: Session,
    *,
    service: Service,
    actor_id: UUID | None = None,
    is_super_admin: bool = False,
) -> None:
    try:
        # Global lock order: vendor_profiles (FOR SHARE) -> services (FOR UPDATE)
        locked_provider = db.scalar(
            select(VendorProfile)
            .where(VendorProfile.id == service.provider_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if not is_super_admin and actor_id is not None and (
            locked_provider is None or locked_provider.user_id != actor_id
        ):
            raise PermissionError("You can only delete your own services")
        if locked_provider is None:
            raise LookupError("Vendor profile not found")

        locked_service = db.scalar(
            select(Service)
            .where(Service.id == service.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked_service is None:
            raise LookupError("Service not found")
        if locked_service.provider_id != locked_provider.id:
            raise PermissionError("Service ownership changed during delete. Please retry.")

        service_id = locked_service.id
        service_title = locked_service.title
        provider_id = locked_service.provider_id
        business_name = locked_provider.business_name if locked_provider else "Provider"
        effective_actor = (
            actor_id
            if actor_id is not None
            else (locked_provider.user_id if locked_provider else None)
        )

        # Booking history preserved via ON DELETE SET NULL (service_id)
        db.delete(locked_service)
        db.flush()

        log_activity(
            db,
            action_type="service_deleted",
            title="Service deleted",
            description=f"{business_name} deleted service '{service_title}'.",
            actor_id=effective_actor,
            provider_id=provider_id,
            entity_type="service",
            entity_id=service_id,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
