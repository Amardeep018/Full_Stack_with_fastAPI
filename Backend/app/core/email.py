from email.message import EmailMessage
import html
import logging
import smtplib

from app.core.config import settings
from app.core.security import mask_email

logger = logging.getLogger("wsegvp.email")


def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    body_html: str | None = None,
    *,
    event_type: str = "generic",
    correlation_id: str | None = None,
) -> bool:
    """
    Send a plain-text (and optional HTML) email via SMTP when configured.
    Never logs OTP codes, password-reset URLs/tokens, email bodies, raw
    recipient addresses, or SMTP credentials in any environment.
    """
    recipient_masked = mask_email(to_email)

    if not settings.smtp_host or not settings.smtp_from_email:
        if settings.is_production:
            logger.error(
                "Email delivery skipped (event=%s, status=unconfigured_prod, provider=smtp, recipient=%s, correlation_id=%s).",
                event_type,
                recipient_masked,
                correlation_id,
            )
            return False

        # Safe local development fallback: never emit body, OTP, or reset tokens to logs
        logger.warning(
            "Email delivery skipped (event=%s, status=unconfigured_dev, provider=smtp, recipient=%s, correlation_id=%s).",
            event_type,
            recipient_masked,
            correlation_id,
        )
        return True

    message = EmailMessage()
    message["From"] = settings.smtp_from_email
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body_text)
    if body_html:
        message.add_alternative(body_html, subtype="html")

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username and settings.smtp_password:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)
        logger.info(
            "Email delivered (event=%s, status=sent, provider=smtp, recipient=%s, correlation_id=%s).",
            event_type,
            recipient_masked,
            correlation_id,
        )
        return True
    except Exception as exc:
        logger.error(
            "Email delivery failed (event=%s, status=failed, provider=smtp, recipient=%s, error_type=%s, correlation_id=%s).",
            event_type,
            recipient_masked,
            type(exc).__name__,
            correlation_id,
        )
        return False


def send_registration_otp_email(
    to_email: str,
    first_name: str,
    otp_code: str,
    expires_minutes: int,
) -> bool:
    safe_name = html.escape(first_name or "there")
    subject = "Verify your WSEGVP email address"
    body_text = (
        f"Hi {first_name or 'there'},\n\n"
        "Thank you for registering with WSEGVP.\n\n"
        f"Your 6-digit email verification code is: {otp_code}\n\n"
        f"This code expires in {expires_minutes} minutes and can only be used once.\n"
        "If you did not create this account, please ignore this email.\n\n"
        "— WSEGVP Team"
    )
    body_html = f"""\
<!doctype html>
<html>
  <body style="font-family: Arial, sans-serif; background:#f8f7f4; padding:24px; color:#1f2937;">
    <div style="max-width:520px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #e5e7eb;">
      <h2 style="margin:0 0 8px; color:#17243a;">Verify Your Email</h2>
      <p style="margin:0 0 20px; font-size:14px; color:#4b5563;">
        Hi {safe_name}, welcome to <strong>WSEGVP</strong>. Enter the verification code below to activate your account:
      </p>
      <div style="text-align:center; background:#faf8f4; border:1px solid #e8dfd0; border-radius:10px; padding:18px; margin:20px 0;">
        <span style="font-size:32px; font-weight:700; letter-spacing:8px; color:#17243a;">{otp_code}</span>
      </div>
      <p style="margin:0 0 12px; font-size:13px; color:#6b7280;">
        This code expires in <strong>{expires_minutes} minutes</strong> and can only be used once.
      </p>
      <p style="margin:0; font-size:12px; color:#9ca3af;">
        Never share this code with anyone. If you did not sign up for WSEGVP, you can safely ignore this email.
      </p>
    </div>
  </body>
</html>"""
    return send_email(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        event_type="registration_otp",
    )


def send_welcome_email(to_email: str, first_name: str) -> bool:
    safe_name = html.escape(first_name or "there")
    subject = "Welcome to WSEGVP — Email Verified"
    body_text = (
        f"Hi {first_name or 'there'},\n\n"
        "Your email has been verified and your WSEGVP account is now active.\n"
        f"Sign in anytime at: {settings.frontend_url.rstrip('/')}/login\n\n"
        "— WSEGVP Team"
    )
    body_html = f"""\
<!doctype html>
<html>
  <body style="font-family: Arial, sans-serif; background:#f8f7f4; padding:24px; color:#1f2937;">
    <div style="max-width:520px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #e5e7eb;">
      <h2 style="margin:0 0 8px; color:#17243a;">Welcome to WSEGVP!</h2>
      <p style="margin:0 0 16px; font-size:14px; color:#4b5563;">
        Hi {safe_name}, your email address is verified and your account is active. You can now sign in and start planning your special events.
      </p>
      <a href="{html.escape(settings.frontend_url.rstrip('/'))}/login"
         style="display:inline-block; background:#17243a; color:#ffffff; text-decoration:none; padding:12px 22px; border-radius:8px; font-size:14px; font-weight:600;">
        Sign In to WSEGVP
      </a>
    </div>
  </body>
</html>"""
    return send_email(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        event_type="welcome",
    )


def send_provider_otp_email(
    to_email: str,
    contact_person: str,
    business_name: str,
    otp_code: str,
    expires_minutes: int,
) -> bool:
    safe_name = html.escape(contact_person or "there")
    safe_business = html.escape(business_name or "your business")
    subject = "Verify your WSEGVP Service Provider email"
    body_text = (
        f"Hi {contact_person or 'there'},\n\n"
        f"We received a service provider application for {business_name}.\n\n"
        f"Your 6-digit email verification code is: {otp_code}\n\n"
        f"This code expires in {expires_minutes} minutes and can only be used once.\n"
        "Note: Verifying your email submits your application for review. "
        "Provider approval is completed separately by our moderation team.\n\n"
        "— WSEGVP Team"
    )
    body_html = f"""\
<!doctype html>
<html>
  <body style="font-family: Arial, sans-serif; background:#f8f7f4; padding:24px; color:#1f2937;">
    <div style="max-width:520px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #e5e7eb;">
      <h2 style="margin:0 0 8px; color:#17243a;">Verify Business Email</h2>
      <p style="margin:0 0 20px; font-size:14px; color:#4b5563;">
        Hi {safe_name}, thank you for applying with <strong>{safe_business}</strong> on WSEGVP. Enter the code below to verify your business email:
      </p>
      <div style="text-align:center; background:#faf8f4; border:1px solid #e8dfd0; border-radius:10px; padding:18px; margin:20px 0;">
        <span style="font-size:32px; font-weight:700; letter-spacing:8px; color:#17243a;">{otp_code}</span>
      </div>
      <p style="margin:0 0 12px; font-size:13px; color:#6b7280;">
        This code expires in <strong>{expires_minutes} minutes</strong> and can only be used once.
      </p>
      <p style="margin:0; font-size:12px; color:#9ca3af;">
        Email verification confirms ownership of this email only. Final provider approval is handled separately by a Moderator or Super Admin.
      </p>
    </div>
  </body>
</html>"""
    return send_email(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        event_type="provider_otp",
    )


def send_provider_application_verified_email(
    to_email: str,
    contact_person: str,
    business_name: str,
) -> bool:
    safe_name = html.escape(contact_person or "there")
    safe_business = html.escape(business_name or "your business")
    subject = "WSEGVP Application Email Verified — Pending Review"
    body_text = (
        f"Hi {contact_person or 'there'},\n\n"
        f"Your business email for {business_name} has been verified.\n"
        "Your application is now in the queue for Moderator / Admin approval.\n"
        "You will be notified once a review decision is made.\n\n"
        "— WSEGVP Team"
    )
    body_html = f"""\
<!doctype html>
<html>
  <body style="font-family: Arial, sans-serif; background:#f8f7f4; padding:24px; color:#1f2937;">
    <div style="max-width:520px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #e5e7eb;">
      <h2 style="margin:0 0 8px; color:#17243a;">Email Verified — Pending Review</h2>
      <p style="margin:0 0 16px; font-size:14px; color:#4b5563;">
        Hi {safe_name}, your email for <strong>{safe_business}</strong> is verified. Our team will review your application and notify you once approved.
      </p>
    </div>
  </body>
</html>"""
    return send_email(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        body_html=body_html,
        event_type="provider_application_verified",
    )


def send_password_reset_email(to_email: str, first_name: str, reset_token: str) -> bool:
    reset_url = (
        f"{settings.frontend_url.rstrip('/')}/reset-password?token={reset_token}"
    )
    subject = "Reset your WSEGVP password"
    body_text = (
        f"Hi {first_name},\n\n"
        "We received a request to reset your password for your WSEGVP account.\n\n"
        f"Reset your password using this link (valid for "
        f"{settings.password_reset_expire_minutes} minutes):\n"
        f"{reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this email.\n\n"
        "— WSEGVP Team"
    )
    return send_email(
        to_email=to_email,
        subject=subject,
        body_text=body_text,
        event_type="password_reset",
    )
