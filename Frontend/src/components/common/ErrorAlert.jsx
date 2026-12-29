import { AlertCircle, CheckCircle2, RefreshCw } from "lucide-react";

const ERROR_CODE_HINTS = {
  service_duration_not_configured:
    "Set a positive duration in minutes before this service can accept bookings.",
  slot_interval_not_configured:
    "Configure a positive slot generation interval before generating slots.",
  timezone_not_configured:
    "The provider must configure a canonical IANA timezone before bookings or slots are available.",
  no_active_resources:
    "This service has no active resources assigned yet.",
  resource_availability_not_configured:
    "Add at least one active weekly operating window for this resource.",
  outside_operating_hours:
    "The selected range falls outside this resource's configured operating hours.",
  slot_blacked_out:
    "The selected range overlaps an existing blackout period.",
  resource_slot_unavailable:
    "This resource is already booked during the selected time slot.",
  slot_unavailable:
    "This slot was just reserved or blocked. Refresh slots and choose another time.",
  idempotency_key_conflict:
    "This request key was already used with different booking details.",
  self_booking_not_allowed:
    "Providers cannot create bookings for their own services.",
  event_not_bookable:
    "Cancelled or completed events cannot be linked to new bookings.",
  past_booking_not_allowed:
    "Choose a future time slot.",
  invalid_slot_duration:
    "Selected slot length must exactly match the configured service duration.",
  booking_too_early_to_start:
    "Bookings can only be started within 15 minutes of the scheduled start time.",
  cancellation_reason_required:
    "Provide a clear cancellation reason when cancelling an in-progress booking.",
  customer_cannot_cancel_in_progress:
    "In-progress bookings cannot be self-cancelled. Please contact the provider or support.",
  cancellation_window_passed:
    "Confirmed bookings cannot be self-cancelled once the scheduled slot has started.",
  invalid_status_transition:
    "Bookings must follow pending → confirmed → in_progress → completed.",
  forbidden_transition:
    "You do not have permission to perform this status change.",
};

function ErrorAlert({
  title,
  message,
  code,
  variant = "error",
  onRetry,
}) {
  if (!message) return null;

  const isSuccess = variant === "success";
  const isWarning = variant === "warning";

  const containerClasses = isSuccess
    ? "border-green-200 bg-green-50 text-green-800"
    : isWarning
      ? "border-amber-200 bg-amber-50 text-amber-900"
      : "border-red-200 bg-red-50 text-red-800";

  const Icon = isSuccess ? CheckCircle2 : AlertCircle;
  const hint = !isSuccess && code ? ERROR_CODE_HINTS[code] : null;

  return (
    <div
      role={isSuccess ? "status" : "alert"}
      className={`rounded-xl border p-4 text-sm ${containerClasses}`}
    >
      <div className="flex items-start gap-3">
        <Icon size={18} className="mt-0.5 shrink-0" />
        <div className="min-w-0 flex-1">
          {title && <p className="font-semibold">{title}</p>}
          <p className={title ? "mt-1 text-xs leading-5" : "text-xs leading-5"}>
            {message}
          </p>
          {hint && <p className="mt-1 text-xs opacity-90">{hint}</p>}
          {code && (
            <p className="mt-1 font-mono text-[11px] opacity-75">
              Code: {code}
            </p>
          )}
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-current/25 bg-white/70 px-3 py-1.5 text-xs font-semibold transition hover:bg-white"
            >
              <RefreshCw size={13} /> Retry
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export default ErrorAlert;
