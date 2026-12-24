import { useState } from "react";
import { Link } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Eye,
  EyeOff,
  UserRound,
  Mail,
  LockKeyhole,
  CheckCircle2,
  Building2,
} from "lucide-react";

import AuthLayout from "../../components/layout/AuthLayout";
import OtpVerificationCard from "../../components/auth/OtpVerificationCard";
import { registerSchema } from "../../schemas/registerSchema";
import api, { extractApiError } from "../../services/api";

function RegisterPage() {
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [unverifiedEmail, setUnverifiedEmail] = useState("");
  const [pendingVerification, setPendingVerification] = useState(null);
  const [isVerified, setIsVerified] = useState(false);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(registerSchema),
    defaultValues: {
      firstName: "",
      lastName: "",
      email: "",
      password: "",
      confirmPassword: "",
      termsAccepted: false,
    },
  });

  const onSubmit = async (formData) => {
    setErrorMessage("");
    setUnverifiedEmail("");

    try {
      const response = await api.post("/auth/register", formData);
      const data = response.data;

      setPendingVerification({
        email: formData.email.trim().toLowerCase(),
        maskedEmail: data?.masked_email,
        cooldown: data?.resend_after_seconds ?? 60,
        expires: data?.expires_in_seconds ?? 300,
      });
      reset();
    } catch (error) {
      const code = error?.response?.headers?.["x-error-code"];
      if (code === "email_unverified_exists") {
        setUnverifiedEmail(formData.email.trim().toLowerCase());
      }
      setErrorMessage(
        extractApiError(error, "Registration failed. Please try again.")
      );
    }
  };

  const handleOpenExistingVerification = async () => {
    if (!unverifiedEmail) return;
    setErrorMessage("");
    try {
      const response = await api.post("/auth/resend-verification", {
        email: unverifiedEmail,
      });
      setPendingVerification({
        email: unverifiedEmail,
        cooldown: response.data?.resend_after_seconds ?? 60,
        expires: response.data?.expires_in_seconds ?? 300,
      });
    } catch (error) {
      setErrorMessage(
        extractApiError(error, "Please wait before requesting a new code.")
      );
      setPendingVerification({
        email: unverifiedEmail,
        cooldown: Number(error?.response?.headers?.["retry-after"]) || 60,
        expires: 300,
      });
    }
  };

  const inputClass =
    "w-full rounded-lg border border-gray-300 py-3 pl-11 pr-4 text-sm outline-none transition focus:border-[#C5A46D] focus:ring-2 focus:ring-[#C5A46D]/20";

  if (pendingVerification) {
    return (
      <AuthLayout>
        <div className="mx-auto w-full max-w-md">
          <OtpVerificationCard
            email={pendingVerification.email}
            maskedEmail={pendingVerification.maskedEmail}
            initialCooldownSeconds={pendingVerification.cooldown}
            initialExpiresSeconds={pendingVerification.expires}
            onVerified={() => setIsVerified(true)}
            onBack={() => {
              setPendingVerification(null);
              setIsVerified(false);
            }}
          />

          {isVerified && (
            <div className="mt-6 text-center">
              <Link
                to="/login"
                className="inline-block w-full rounded-lg bg-[#17243A] py-3 text-sm font-semibold text-white transition hover:bg-[#263954]"
              >
                Continue to Sign In
              </Link>
            </div>
          )}
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <div className="mx-auto w-full max-w-md">
        <div className="mb-7 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-[#F4EBDD]">
            <UserRound className="h-7 w-7 text-[#A88752]" />
          </div>

          <h2 className="font-serif text-3xl font-semibold text-[#17243A]">
            Create Your Account
          </h2>

          <p className="mt-2 text-sm text-gray-500">
            Join WSEGVP and start planning your special events.
          </p>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="mb-5 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            <p>{errorMessage}</p>
            {unverifiedEmail && (
              <button
                type="button"
                onClick={handleOpenExistingVerification}
                className="mt-2 text-xs font-semibold text-red-900 underline"
              >
                Verify this email with OTP →
              </button>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit(onSubmit)} noValidate>
          <div className="mb-4">
            <label
              htmlFor="firstName"
              className="mb-2 block text-sm font-medium text-[#17243A]"
            >
              First Name
            </label>

            <div className="relative">
              <UserRound className="absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-gray-400" />
              <input
                id="firstName"
                type="text"
                autoComplete="given-name"
                placeholder="Enter your first name"
                {...register("firstName")}
                className={inputClass}
              />
            </div>

            {errors.firstName && (
              <p className="mt-1 text-xs text-red-600">
                {errors.firstName.message}
              </p>
            )}
          </div>

          <div className="mb-4">
            <label
              htmlFor="lastName"
              className="mb-2 block text-sm font-medium text-[#17243A]"
            >
              Last Name
            </label>

            <div className="relative">
              <UserRound className="absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-gray-400" />
              <input
                id="lastName"
                type="text"
                autoComplete="family-name"
                placeholder="Enter your last name"
                {...register("lastName")}
                className={inputClass}
              />
            </div>

            {errors.lastName && (
              <p className="mt-1 text-xs text-red-600">
                {errors.lastName.message}
              </p>
            )}
          </div>

          <div className="mb-4">
            <label
              htmlFor="email"
              className="mb-2 block text-sm font-medium text-[#17243A]"
            >
              Email Address
            </label>

            <div className="relative">
              <Mail className="absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-gray-400" />
              <input
                id="email"
                type="email"
                autoComplete="email"
                placeholder="Enter your email"
                {...register("email")}
                className={inputClass}
              />
            </div>

            {errors.email && (
              <p className="mt-1 text-xs text-red-600">
                {errors.email.message}
              </p>
            )}
          </div>

          <div className="mb-4">
            <label
              htmlFor="password"
              className="mb-2 block text-sm font-medium text-[#17243A]"
            >
              Password
            </label>

            <div className="relative">
              <LockKeyhole className="absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-gray-400" />
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                placeholder="Create a password"
                {...register("password")}
                className={`${inputClass} pr-12`}
              />

              <button
                type="button"
                onClick={() => setShowPassword((current) => !current)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500"
              >
                {showPassword ? (
                  <EyeOff className="h-5 w-5" />
                ) : (
                  <Eye className="h-5 w-5" />
                )}
              </button>
            </div>

            {errors.password && (
              <p className="mt-1 text-xs text-red-600">
                {errors.password.message}
              </p>
            )}
          </div>

          <div className="mb-4">
            <label
              htmlFor="confirmPassword"
              className="mb-2 block text-sm font-medium text-[#17243A]"
            >
              Confirm Password
            </label>

            <div className="relative">
              <LockKeyhole className="absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-gray-400" />
              <input
                id="confirmPassword"
                type={showConfirmPassword ? "text" : "password"}
                autoComplete="new-password"
                placeholder="Confirm your password"
                {...register("confirmPassword")}
                className={`${inputClass} pr-12`}
              />

              <button
                type="button"
                onClick={() => setShowConfirmPassword((current) => !current)}
                aria-label={
                  showConfirmPassword
                    ? "Hide confirm password"
                    : "Show confirm password"
                }
                className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-500"
              >
                {showConfirmPassword ? (
                  <EyeOff className="h-5 w-5" />
                ) : (
                  <Eye className="h-5 w-5" />
                )}
              </button>
            </div>

            {errors.confirmPassword && (
              <p className="mt-1 text-xs text-red-600">
                {errors.confirmPassword.message}
              </p>
            )}
          </div>

          <div className="mb-5">
            <label className="flex items-start gap-2 text-sm text-gray-600">
              <input
                type="checkbox"
                {...register("termsAccepted")}
                className="mt-1 h-4 w-4 accent-[#A88752]"
              />

              <span>
                I agree to the{" "}
                <span className="font-medium text-[#A88752]">
                  Terms & Conditions
                </span>{" "}
                and Privacy Policy.
              </span>
            </label>

            {errors.termsAccepted && (
              <p className="mt-1 text-xs text-red-600">
                {errors.termsAccepted.message}
              </p>
            )}
          </div>

          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full rounded-lg bg-[#17243A] py-3 font-semibold text-white transition hover:bg-[#263954] disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting ? "Creating Account..." : "Create Account"}
          </button>
        </form>

        <p className="mt-6 text-center text-sm text-gray-600">
          Already have an account?{" "}
          <Link
            to="/login"
            className="font-semibold text-[#A88752] hover:underline"
          >
            Sign In
          </Link>
        </p>

        <div className="my-5 flex items-center gap-3">
          <div className="h-px flex-1 bg-gray-200" />
          <span className="text-xs text-gray-400">OR</span>
          <div className="h-px flex-1 bg-gray-200" />
        </div>

        <div className="rounded-xl border border-[#E8DFD0] bg-[#FAF8F4] p-4 text-center">
          <div className="mb-2 flex justify-center">
            <Building2 className="h-6 w-6 text-[#A88752]" />
          </div>

          <p className="text-sm font-semibold text-[#17243A]">
            Are you a Service Provider?
          </p>

          <p className="mt-1 text-xs text-gray-500">
            Register your business and apply to join our platform.
          </p>

          <Link
            to="/provider/register"
            className="mt-3 inline-block text-sm font-semibold text-[#A88752] transition hover:underline"
          >
            Apply as a Provider →
          </Link>
        </div>

        <div className="mt-4 flex items-center justify-center gap-1.5 text-[11px] text-gray-400">
          <CheckCircle2 size={13} />
          <span>Email OTP verification required before first sign in.</span>
        </div>
      </div>
    </AuthLayout>
  );
}

export default RegisterPage;
