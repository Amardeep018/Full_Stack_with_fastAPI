import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Building2,
  UserRound,
  Mail,
  Phone,
  MapPin,
  BriefcaseBusiness,
  FileText,
  CheckCircle2,
  ArrowLeft,
} from "lucide-react";

import AuthLayout from "../../components/layout/AuthLayout";
import OtpVerificationCard from "../../components/auth/OtpVerificationCard";
import { providerSchema } from "../../schemas/providerSchema";
import api, { extractApiError } from "../../services/api";

const defaultServiceCategories = [
  "Venue",
  "Catering",
  "Photography",
  "Decoration",
  "Entertainment",
  "Other",
];

function ProviderRegisterPage() {
  const [categories, setCategories] = useState(defaultServiceCategories);
  const [pendingVerification, setPendingVerification] = useState(null);
  const [verifiedApplication, setVerifiedApplication] = useState(null);
  const [unverifiedEmail, setUnverifiedEmail] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    let active = true;
    api
      .get("/providers/categories")
      .then((res) => {
        if (
          active &&
          Array.isArray(res.data?.categories) &&
          res.data.categories.length
        ) {
          setCategories(res.data.categories);
        }
      })
      .catch(() => {
        // Keep defaultServiceCategories fallback
      });
    return () => {
      active = false;
    };
  }, []);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(providerSchema),
    defaultValues: {
      businessName: "",
      contactPerson: "",
      email: "",
      phone: "",
      serviceCategory: "",
      businessLocation: "",
      businessDescription: "",
      termsAccepted: false,
    },
  });

  const onSubmit = async (data) => {
    setErrorMessage("");
    setUnverifiedEmail("");

    try {
      const response = await api.post("/providers/applications", data);
      const result = response.data;
      setPendingVerification({
        email: data.email.trim().toLowerCase(),
        maskedEmail: result?.masked_email,
        cooldown: result?.resend_after_seconds ?? 60,
        expires: result?.expires_in_seconds ?? 300,
      });
      reset();
    } catch (error) {
      const code = error?.response?.headers?.["x-error-code"];
      if (code === "email_unverified_exists") {
        setUnverifiedEmail(data.email.trim().toLowerCase());
      }
      setErrorMessage(
        extractApiError(
          error,
          "Could not submit your application. Please try again."
        )
      );
    }
  };

  const handleOpenExistingVerification = async () => {
    if (!unverifiedEmail) return;
    setErrorMessage("");
    try {
      const response = await api.post(
        "/providers/applications/resend-verification",
        { email: unverifiedEmail }
      );
      setPendingVerification({
        email: unverifiedEmail,
        cooldown: response.data?.resend_after_seconds ?? 60,
        expires: response.data?.expires_in_seconds ?? 300,
      });
    } catch (error) {
      const retryAfter = Number(error?.response?.headers?.["retry-after"]);
      setPendingVerification({
        email: unverifiedEmail,
        cooldown:
          Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : 60,
        expires: 300,
      });
    }
  };

  const inputClass =
    "w-full rounded-lg border border-gray-300 bg-white px-4 py-3 text-sm text-gray-800 outline-none transition focus:border-gray-900 focus:ring-1 focus:ring-gray-900";

  const renderError = (error) =>
    error ? (
      <p className="mt-1 text-xs text-red-600">{error.message}</p>
    ) : null;

  if (verifiedApplication) {
    return (
      <AuthLayout>
        <div className="mx-auto w-full max-w-xl">
          <div
            className="rounded-xl border border-green-200 bg-green-50 p-6"
            role="status"
          >
            <CheckCircle2 size={36} className="mb-3 text-green-600" />

            <h2 className="text-xl font-semibold text-green-800">
              Email Verified — Pending Admin Approval
            </h2>

            <p className="mt-2 text-sm leading-6 text-green-700">
              {verifiedApplication.message ||
                "Your business email is verified. Our moderation team will review your application separately and notify you once approved."}
            </p>

            <div className="mt-4 rounded-lg bg-white/85 p-3.5 text-xs text-green-900">
              <p>
                <span className="font-semibold">Business:</span>{" "}
                {verifiedApplication.business_name}
              </p>
              <p className="mt-1">
                <span className="font-semibold">Email Status:</span> VERIFIED
              </p>
              <p className="mt-1">
                <span className="font-semibold">Approval Status:</span>{" "}
                <span className="uppercase">
                  {verifiedApplication.status}
                </span>
              </p>
              {verifiedApplication.id && (
                <p className="mt-1 break-all">
                  <span className="font-semibold">Reference ID:</span>{" "}
                  {verifiedApplication.id}
                </p>
              )}
            </div>

            <Link
              to="/login"
              className="mt-5 inline-block text-sm font-semibold text-gray-900 underline"
            >
              Return to Login
            </Link>
          </div>
        </div>
      </AuthLayout>
    );
  }

  if (pendingVerification) {
    return (
      <AuthLayout>
        <OtpVerificationCard
          email={pendingVerification.email}
          maskedEmail={pendingVerification.maskedEmail}
          verifyEndpoint="/providers/applications/verify-email"
          resendEndpoint="/providers/applications/resend-verification"
          initialCooldownSeconds={pendingVerification.cooldown}
          initialExpiresSeconds={pendingVerification.expires}
          title="Verify Business Email"
          onVerified={(data) => setVerifiedApplication(data)}
          onBack={() => setPendingVerification(null)}
        />
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <div className="mx-auto w-full max-w-xl">
        <Link
          to="/login"
          className="mb-5 inline-flex items-center gap-2 text-sm text-gray-500 transition hover:text-gray-900"
        >
          <ArrowLeft size={16} />
          Back to Login
        </Link>

        <div className="mb-7">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-gray-100">
            <Building2 size={24} className="text-gray-800" />
          </div>

          <h1 className="text-3xl font-semibold text-gray-900">
            Become a Service Provider
          </h1>

          <p className="mt-2 text-sm leading-6 text-gray-500">
            Submit your business details and verify your email via OTP. Final
            provider approval is reviewed separately by our moderation team.
          </p>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-5" noValidate>
          {errorMessage && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
            >
              <p>{errorMessage}</p>
              {unverifiedEmail && (
                <button
                  type="button"
                  onClick={handleOpenExistingVerification}
                  className="mt-2 text-xs font-semibold text-red-900 underline"
                >
                  Verify this business email with OTP →
                </button>
              )}
            </div>
          )}

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Business Name
            </label>
            <div className="relative">
              <Building2
                size={18}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
              />
              <input
                {...register("businessName")}
                placeholder="Enter your business name"
                className={`${inputClass} pl-10`}
              />
            </div>
            {renderError(errors.businessName)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Contact Person Name
            </label>
            <div className="relative">
              <UserRound
                size={18}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
              />
              <input
                {...register("contactPerson")}
                placeholder="Enter contact person name"
                className={`${inputClass} pl-10`}
              />
            </div>
            {renderError(errors.contactPerson)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Email Address
            </label>
            <div className="relative">
              <Mail
                size={18}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
              />
              <input
                type="email"
                {...register("email")}
                placeholder="business@example.com"
                className={`${inputClass} pl-10`}
              />
            </div>
            {renderError(errors.email)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Phone Number
            </label>
            <div className="relative">
              <Phone
                size={18}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
              />
              <input
                type="tel"
                {...register("phone")}
                placeholder="Enter phone number with country code if needed"
                className={`${inputClass} pl-10`}
              />
            </div>
            {renderError(errors.phone)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Service Category
            </label>
            <div className="relative">
              <BriefcaseBusiness
                size={18}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
              />
              <select
                {...register("serviceCategory")}
                className={`${inputClass} appearance-none pl-10`}
              >
                <option value="">Select service category</option>
                {categories.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
            </div>
            {renderError(errors.serviceCategory)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Business Location
            </label>
            <div className="relative">
              <MapPin
                size={18}
                className="absolute left-3 top-4 text-gray-400"
              />
              <input
                {...register("businessLocation")}
                placeholder="Enter city, state or business address"
                className={`${inputClass} pl-10`}
              />
            </div>
            {renderError(errors.businessLocation)}
          </div>

          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700">
              Business Description
            </label>
            <div className="relative">
              <FileText
                size={18}
                className="absolute left-3 top-4 text-gray-400"
              />
              <textarea
                {...register("businessDescription")}
                rows={4}
                placeholder="Describe your services and experience..."
                className={`${inputClass} resize-none pl-10`}
              />
            </div>
            {renderError(errors.businessDescription)}
          </div>

          <div>
            <label className="flex items-start gap-3 text-sm text-gray-600">
              <input
                type="checkbox"
                {...register("termsAccepted")}
                className="mt-1 h-4 w-4 accent-gray-900"
              />
              <span>
                I agree to the Terms & Conditions and confirm that
                the business information provided is accurate.
              </span>
            </label>
            {renderError(errors.termsAccepted)}
          </div>

          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full rounded-lg bg-gray-900 px-5 py-3.5 text-sm font-semibold text-white transition hover:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isSubmitting ? "Submitting Application..." : "Submit Application"}
          </button>

          <p className="text-center text-sm text-gray-500">
            Already have an account?{" "}
            <Link
              to="/login"
              className="font-semibold text-gray-900 hover:underline"
            >
              Sign In
            </Link>
          </p>
        </form>
      </div>
    </AuthLayout>
  );
}

export default ProviderRegisterPage;
