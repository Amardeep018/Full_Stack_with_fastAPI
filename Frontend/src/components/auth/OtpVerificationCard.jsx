import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  MailCheck,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  ArrowLeft,
} from "lucide-react";

import { otpSchema } from "../../schemas/otpSchema";
import api, { extractApiError } from "../../services/api";

function maskEmailFallback(email = "") {
  const normalized = email.trim().toLowerCase();
  if (!normalized.includes("@")) return "***";
  const [local, domain] = normalized.split("@");
  if (local.length <= 2) return `${local[0] || "*"}***@${domain}`;
  return `${local.slice(0, 2)}***@${domain}`;
}

function OtpVerificationCard({
  email,
  maskedEmail,
  verifyEndpoint = "/auth/verify-email",
  resendEndpoint = "/auth/resend-verification",
  initialCooldownSeconds = 60,
  initialExpiresSeconds = 300,
  onVerified,
  onBack,
  title = "Verify Your Email",
  subtitle,
}) {
  const [digits, setDigits] = useState(["", "", "", "", "", ""]);
  const [cooldown, setCooldown] = useState(initialCooldownSeconds);
  const [expiresLeft, setExpiresLeft] = useState(initialExpiresSeconds);
  const [resending, setResending] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [infoMessage, setInfoMessage] = useState("");
  const [verifiedMessage, setVerifiedMessage] = useState("");
  const [focusFirstSignal, setFocusFirstSignal] = useState(0);
  const inputRefs = useRef([]);

  const {
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(otpSchema),
    defaultValues: { otp: "" },
  });

  // Countdown timers for resend cooldown and OTP expiration
  useEffect(() => {
    const timer = setInterval(() => {
      setCooldown((prev) => (prev > 0 ? prev - 1 : 0));
      setExpiresLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    inputRefs.current[0]?.focus();
  }, [focusFirstSignal]);

  const syncDigits = (nextDigits) => {
    setDigits(nextDigits);
    setValue("otp", nextDigits.join(""), { shouldValidate: true });
  };

  const handleDigitChange = (index, rawValue) => {
    const cleaned = rawValue.replace(/\D/g, "");
    if (!cleaned) {
      const next = [...digits];
      next[index] = "";
      syncDigits(next);
      return;
    }

    // Handle multi-digit paste inside one box
    if (cleaned.length > 1) {
      const next = [...digits];
      for (let i = 0; i < 6 && index + i < 6; i += 1) {
        if (cleaned[i]) next[index + i] = cleaned[i];
      }
      syncDigits(next);
      const focusIdx = Math.min(index + cleaned.length, 5);
      inputRefs.current[focusIdx]?.focus();
      return;
    }

    const next = [...digits];
    next[index] = cleaned;
    syncDigits(next);
    if (index < 5) {
      inputRefs.current[index + 1]?.focus();
    }
  };

  const handleKeyDown = (index, event) => {
    if (event.key === "Backspace" && !digits[index] && index > 0) {
      inputRefs.current[index - 1]?.focus();
    }
  };

  const handlePaste = (event) => {
    const pasted = event.clipboardData.getData("text").replace(/\D/g, "").slice(0, 6);
    if (!pasted) return;
    event.preventDefault();
    const next = Array.from({ length: 6 }, (_, i) => pasted[i] || "");
    syncDigits(next);
    inputRefs.current[Math.min(pasted.length, 5)]?.focus();
  };

  const onSubmit = async ({ otp }) => {
    setErrorMessage("");
    setInfoMessage("");

    try {
      const response = await api.post(verifyEndpoint, { email, otp });
      const msg =
        response.data?.message ||
        "Email verified successfully! You can now sign in.";
      setVerifiedMessage(msg);
      if (onVerified) {
        onVerified(response.data);
      }
    } catch (error) {
      const retryAfter = error?.response?.headers?.["retry-after"];
      const code = error?.response?.headers?.["x-error-code"];
      if (code === "otp_max_attempts" || code === "otp_expired") {
        setExpiresLeft(0);
      }
      setErrorMessage(
        extractApiError(
          error,
          retryAfter
            ? `Too many attempts. Try again in ${retryAfter} seconds.`
            : "Invalid verification code. Please try again."
        )
      );
      syncDigits(["", "", "", "", "", ""]);
      setFocusFirstSignal((prev) => prev + 1);
    }
  };

  const handleResend = async () => {
    if (cooldown > 0 || resending) return;
    setResending(true);
    setErrorMessage("");
    setInfoMessage("");

    try {
      const response = await api.post(resendEndpoint, { email });
      setCooldown(response.data?.resend_after_seconds ?? 60);
      setExpiresLeft(response.data?.expires_in_seconds ?? 300);
      syncDigits(["", "", "", "", "", ""]);
      inputRefs.current[0]?.focus();
      setInfoMessage(
        response.data?.message || "A new verification code has been sent."
      );
    } catch (error) {
      const retryAfter = Number(error?.response?.headers?.["retry-after"]);
      if (Number.isFinite(retryAfter) && retryAfter > 0) {
        setCooldown(retryAfter);
      }
      setErrorMessage(
        extractApiError(error, "Could not resend verification code.")
      );
    } finally {
      setResending(false);
    }
  };

  const formattedExpiry = `${Math.floor(expiresLeft / 60)}:${String(
    expiresLeft % 60
  ).padStart(2, "0")}`;

  const displayEmail = maskedEmail || maskEmailFallback(email);

  if (verifiedMessage) {
    return (
      <div className="mx-auto w-full max-w-md text-center" role="status">
        <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-green-100">
          <CheckCircle2 className="h-8 w-8 text-green-600" />
        </div>
        <h2 className="font-serif text-3xl font-semibold text-[#17243A]">
          Email Verified
        </h2>
        <p className="mt-3 text-sm text-gray-600">{verifiedMessage}</p>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-md">
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          className="mb-5 inline-flex items-center gap-2 text-sm text-gray-500 transition hover:text-gray-900"
        >
          <ArrowLeft size={16} /> Back
        </button>
      )}

      <div className="mb-6 text-center">
        <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-[#F4EBDD]">
          <MailCheck className="h-7 w-7 text-[#A88752]" />
        </div>

        <h2 className="font-serif text-3xl font-semibold text-[#17243A]">
          {title}
        </h2>

        <p className="mt-2 text-sm text-gray-500">
          {subtitle || (
            <>
              Enter the 6-digit verification code sent to{" "}
              <span className="font-semibold text-[#17243A]">{displayEmail}</span>.
            </>
          )}
        </p>

        <p className="mt-2 text-xs text-gray-500">
          {expiresLeft > 0 ? (
            <>
              Code expires in{" "}
              <span className="font-semibold text-[#17243A]">{formattedExpiry}</span>
            </>
          ) : (
            <span className="font-semibold text-red-600">
              Code expired — please resend a new code.
            </span>
          )}
        </p>
      </div>

      {infoMessage && (
        <div
          role="status"
          className="mb-4 flex items-start gap-2 rounded-lg border border-green-200 bg-green-50 p-3 text-xs text-green-800"
        >
          <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
          <p>{infoMessage}</p>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="mb-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700"
        >
          <AlertCircle size={16} className="mt-0.5 shrink-0" />
          <p>{errorMessage}</p>
        </div>
      )}

      <form onSubmit={handleSubmit(onSubmit)} noValidate>
        <div
          className="mb-2 flex justify-center gap-2 sm:gap-3"
          onPaste={handlePaste}
        >
          {digits.map((digit, index) => (
            <input
              key={index}
              ref={(el) => {
                inputRefs.current[index] = el;
              }}
              type="text"
              inputMode="numeric"
              autoComplete={index === 0 ? "one-time-code" : "off"}
              maxLength={6}
              value={digit}
              aria-label={`Digit ${index + 1}`}
              onChange={(event) => handleDigitChange(index, event.target.value)}
              onKeyDown={(event) => handleKeyDown(index, event)}
              className="h-12 w-11 rounded-lg border border-gray-300 text-center text-lg font-bold text-[#17243A] outline-none transition focus:border-[#C5A46D] focus:ring-2 focus:ring-[#C5A46D]/25 sm:h-14 sm:w-12"
            />
          ))}
        </div>

        {errors.otp && (
          <p className="mb-3 text-center text-xs text-red-600">
            {errors.otp.message}
          </p>
        )}

        <button
          type="submit"
          disabled={isSubmitting}
          className="mt-4 w-full rounded-lg bg-[#17243A] py-3 text-sm font-semibold text-white transition hover:bg-[#263954] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isSubmitting ? "Verifying..." : "Verify Email"}
        </button>
      </form>

      <div className="mt-5 text-center text-xs text-gray-500">
        Didn&apos;t receive the code?{" "}
        <button
          type="button"
          onClick={handleResend}
          disabled={cooldown > 0 || resending}
          className="inline-flex items-center gap-1 font-semibold text-[#A88752] hover:underline disabled:cursor-not-allowed disabled:text-gray-400 disabled:no-underline"
        >
          <RefreshCw size={12} className={resending ? "animate-spin" : ""} />
          {cooldown > 0
            ? `Resend in ${cooldown}s`
            : resending
              ? "Sending..."
              : "Resend OTP"}
        </button>
      </div>
    </div>
  );
}

export default OtpVerificationCard;
