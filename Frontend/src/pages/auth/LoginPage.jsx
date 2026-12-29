import { useState } from "react";
import {
  Link,
  Navigate,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  ArrowLeft,
  ArrowRight,
  Eye,
  EyeOff,
  Mail,
  LockKeyhole,
  CheckCircle2,
  AlertCircle,
  Apple,
} from "lucide-react";

import AuthLayout from "../../components/layout/AuthLayout";
import OtpVerificationCard from "../../components/auth/OtpVerificationCard";
import { useAuth } from "../../context/AuthContext";
import api, { extractApiError } from "../../services/api";
import {
  loginSchema,
  forgotPasswordSchema,
  resetPasswordSchema,
} from "../../schemas/loginSchema";

function GoogleIcon({ className, size = 19 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <path d="M21 12a9 9 0 1 1-2.64-6.36" />
      <path d="M21 12h-8" />
    </svg>
  );
}

function FacebookIcon({ className, size = 19 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <path d="M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z" />
    </svg>
  );
}

function InstagramIcon({ className, size = 19 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <rect width="20" height="20" x="2" y="2" rx="5" ry="5" />
      <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z" />
      <line x1="17.5" x2="17.51" y1="6.5" y2="6.5" />
    </svg>
  );
}

function FormInput({
  label,
  type = "text",
  placeholder,
  icon: Icon,
  register,
  error,
  rightElement,
  autoComplete = "off",
}) {
  return (
    <div className="form-field">
      {label && <label>{label}</label>}

      <div className={`input-wrapper ${error ? "input-error" : ""}`}>
        {Icon && <Icon className="input-icon" size={19} />}

        <input
          {...register}
          type={type}
          placeholder={placeholder}
          autoComplete={autoComplete}
        />

        {rightElement}
      </div>

      {error && <p className="field-error">{error.message}</p>}
    </div>
  );
}

const AUTH_REDIRECT_BLOCKLIST = new Set([
  "/login",
  "/register",
  "/forgot-password",
  "/reset-password",
]);

function resolveRedirectPath(from) {
  if (!from || typeof from !== "object") return "/dashboard";
  const pathname = typeof from.pathname === "string" ? from.pathname : "";
  if (!pathname.startsWith("/") || pathname.startsWith("//")) return "/dashboard";
  if (AUTH_REDIRECT_BLOCKLIST.has(pathname)) return "/dashboard";
  const search = typeof from.search === "string" ? from.search : "";
  const hash = typeof from.hash === "string" ? from.hash : "";
  return `${pathname}${search}${hash}`;
}

function LoginPage() {
  const location = useLocation();
  return <LoginPageContent key={location.pathname} location={location} />;
}

function LoginPageContent({ location }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { login, isAuthenticated, loading } = useAuth();

  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [notice, setNotice] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [unverifiedEmail, setUnverifiedEmail] = useState("");
  const [showVerifyOtp, setShowVerifyOtp] = useState(false);
  const [otpCooldown, setOtpCooldown] = useState(60);

  const isForgotPage = location.pathname === "/forgot-password";
  const isResetPage = location.pathname === "/reset-password";
  const resetToken = searchParams.get("token") || "";

  const activeSchema = isForgotPage
    ? forgotPasswordSchema
    : isResetPage
      ? resetPasswordSchema
      : loginSchema;

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(activeSchema),
    defaultValues: {
      email: "",
      password: "",
      confirmPassword: "",
    },
  });

  const redirectPath = resolveRedirectPath(location.state?.from);

  if (!loading && isAuthenticated && !isForgotPage && !isResetPage) {
    return <Navigate to={redirectPath} replace />;
  }

  const onSubmit = async (formData) => {
    setNotice("");
    setErrorMessage("");
    setUnverifiedEmail("");

    try {
      if (isForgotPage) {
        const response = await api.post("/auth/forgot-password", {
          email: formData.email,
        });
        setNotice(
          response.data?.message ||
            "If an account exists with this email, a password reset link has been sent."
        );
        reset({ email: "" });
        return;
      }

      if (isResetPage) {
        if (!resetToken) {
          setErrorMessage(
            "Reset token is missing from the link. Please request a new password reset email."
          );
          return;
        }
        const response = await api.post("/auth/reset-password", {
          token: resetToken,
          password: formData.password,
          confirmPassword: formData.confirmPassword,
        });
        setNotice(
          response.data?.message ||
            "Password reset successful. You can now sign in with your new password."
        );
        reset({ password: "", confirmPassword: "" });
        return;
      }

      await login({
        email: formData.email,
        password: formData.password,
        rememberMe,
      });

      navigate(redirectPath, { replace: true });
    } catch (error) {
      const code = error?.response?.headers?.["x-error-code"];
      if (!isForgotPage && !isResetPage && code === "email_not_verified") {
        setUnverifiedEmail(formData.email.trim().toLowerCase());
      }
      setErrorMessage(
        extractApiError(
          error,
          isForgotPage
            ? "Could not start password reset. Please try again."
            : isResetPage
              ? "Password reset failed. The link may be invalid or expired."
              : "Invalid email or password."
        )
      );
    }
  };

  const handleOpenEmailVerification = async () => {
    if (!unverifiedEmail) return;
    setErrorMessage("");
    try {
      const res = await api.post("/auth/resend-verification", {
        email: unverifiedEmail,
      });
      setOtpCooldown(res.data?.resend_after_seconds ?? 60);
    } catch (err) {
      const retryAfter = Number(err?.response?.headers?.["retry-after"]);
      setOtpCooldown(Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : 60);
    }
    setShowVerifyOtp(true);
  };

  const handleSocialLogin = (provider) => {
    setErrorMessage("");
    setNotice(
      `${provider} sign-in will be available after social OAuth integration.`
    );
  };

  const renderLogin = () => (
    <>
      <div className="auth-heading">
        <h2>Welcome Back</h2>
        <p>Let's make your dream event one step closer to reality!</p>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="auth-form" noValidate>
        <FormInput
          type="email"
          placeholder="Email"
          icon={Mail}
          autoComplete="email"
          register={register("email")}
          error={errors.email}
        />

        <FormInput
          type={showPassword ? "text" : "password"}
          placeholder="Password"
          icon={LockKeyhole}
          autoComplete="current-password"
          register={register("password")}
          error={errors.password}
          rightElement={
            <button
              type="button"
              className="password-toggle"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? "Hide password" : "Show password"}
            >
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          }
        />

        <div className="form-options">
          <label className="remember-option">
            <input
              type="checkbox"
              checked={rememberMe}
              onChange={(event) => setRememberMe(event.target.checked)}
            />
            <span>Remember me</span>
          </label>

          <Link to="/forgot-password" className="text-link">
            Forgot Password?
          </Link>
        </div>

        <button
          className="primary-button"
          type="submit"
          disabled={isSubmitting}
        >
          {isSubmitting ? "Signing In..." : "Login"}
        </button>
      </form>

      <div className="social-divider">
        <span />
        <p>or Sign in with</p>
        <span />
      </div>

      <div className="social-grid">
        <button type="button" onClick={() => handleSocialLogin("Google")}>
          <GoogleIcon className="google-icon" size={19} />
          <span>Sign in with Google</span>
        </button>

        <button type="button" onClick={() => handleSocialLogin("Facebook")}>
          <FacebookIcon className="facebook-icon" size={19} />
          <span>Sign in with Facebook</span>
        </button>

        <button type="button" onClick={() => handleSocialLogin("Apple")}>
          <Apple className="apple-icon" size={20} />
          <span>Sign in with Apple</span>
        </button>

        <button type="button" onClick={() => handleSocialLogin("Instagram")}>
          <InstagramIcon className="instagram-icon" size={19} />
          <span>Sign in with Instagram</span>
        </button>
      </div>

      <p className="account-prompt">
        Don't have an account yet?{" "}
        <Link to="/register" className="text-link">
          Create Account
        </Link>
      </p>
    </>
  );

  const renderForgotPassword = () => (
    <>
      <Link to="/login" className="back-link">
        <ArrowLeft size={17} /> Back to login
      </Link>

      <div className="auth-heading">
        <h2>Forgot Password?</h2>
        <p>
          Enter your registered email address to receive a password reset link.
        </p>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="auth-form" noValidate>
        <FormInput
          type="email"
          placeholder="Email"
          icon={Mail}
          autoComplete="email"
          register={register("email")}
          error={errors.email}
        />

        <button className="primary-button" type="submit" disabled={isSubmitting}>
          {isSubmitting ? "Sending Link..." : "Continue"} <ArrowRight size={17} />
        </button>
      </form>
    </>
  );

  const renderResetPassword = () => (
    <>
      <Link to="/login" className="back-link">
        <ArrowLeft size={17} /> Back to login
      </Link>

      <div className="auth-heading">
        <h2>Reset Password</h2>
        <p>Create a new password for your account.</p>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="auth-form" noValidate>
        <FormInput
          label="New Password"
          type={showPassword ? "text" : "password"}
          placeholder="Enter new password"
          icon={LockKeyhole}
          autoComplete="new-password"
          register={register("password")}
          error={errors.password}
          rightElement={
            <button
              type="button"
              className="password-toggle"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? "Hide password" : "Show password"}
            >
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          }
        />

        <FormInput
          label="Confirm Password"
          type="password"
          placeholder="Confirm new password"
          icon={LockKeyhole}
          autoComplete="new-password"
          register={register("confirmPassword")}
          error={errors.confirmPassword}
        />

        <button className="primary-button" type="submit" disabled={isSubmitting}>
          {isSubmitting ? "Resetting..." : "Reset Password"}
        </button>
      </form>
    </>
  );

  if (showVerifyOtp && unverifiedEmail) {
    return (
      <AuthLayout>
        <OtpVerificationCard
          email={unverifiedEmail}
          initialCooldownSeconds={otpCooldown}
          onVerified={() => {
            setShowVerifyOtp(false);
            setUnverifiedEmail("");
            setNotice("Email verified successfully! You can now sign in.");
          }}
          onBack={() => setShowVerifyOtp(false)}
        />
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <div className="auth-page-content">
        {isForgotPage
          ? renderForgotPassword()
          : isResetPage
            ? renderResetPassword()
            : renderLogin()}

        {errorMessage && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            <AlertCircle size={17} className="mt-0.5 shrink-0" />
            <div>
              <p>{errorMessage}</p>
              {unverifiedEmail && (
                <button
                  type="button"
                  onClick={handleOpenEmailVerification}
                  className="mt-1.5 text-xs font-semibold text-red-900 underline"
                >
                  Verify email with OTP →
                </button>
              )}
            </div>
          </div>
        )}

        {notice && (
          <div className="form-notice" role="status">
            <CheckCircle2 size={17} />
            <div>
              <p>{notice}</p>
              {isResetPage && (
                <Link to="/login" className="mt-1 inline-block font-semibold underline">
                  Go to Sign In
                </Link>
              )}
            </div>
          </div>
        )}
      </div>
    </AuthLayout>
  );
}

export default LoginPage;
