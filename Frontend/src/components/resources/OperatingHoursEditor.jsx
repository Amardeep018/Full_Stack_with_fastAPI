import { useState } from "react";
import { Plus, Trash2, Save, Clock, Moon } from "lucide-react";

import {
  DAY_OPTIONS,
  validateOperatingHourWindows,
} from "../../utils/timezone";
import { availabilityConfigSchema } from "../../schemas/resourceSchema";
import { extractApiError, extractErrorCode } from "../../services/api";
import ErrorAlert from "../common/ErrorAlert";
import StatusBadge from "../common/StatusBadge";

function OperatingHoursEditor({
  initialSlotInterval,
  initialHours = [],
  providerTimezone,
  onSave,
}) {
  const [slotIntervalMinutes, setSlotIntervalMinutes] = useState(
    initialSlotInterval != null ? String(initialSlotInterval) : ""
  );
  const [hours, setHours] = useState(() =>
    initialHours.map((row) => ({
      id: row.id,
      dayOfWeek: Number(row.day_of_week ?? row.dayOfWeek ?? 0),
      openTime: String(row.open_time ?? row.openTime ?? "").slice(0, 5),
      closeTime: String(row.close_time ?? row.closeTime ?? "").slice(0, 5),
      spansMidnight: Boolean(row.spans_midnight ?? row.spansMidnight ?? false),
      isActive: row.is_active ?? row.isActive ?? true,
    }))
  );
  const [validationErrors, setValidationErrors] = useState([]);
  const [submitError, setSubmitError] = useState("");
  const [submitCode, setSubmitCode] = useState(null);
  const [successMsg, setSuccessMsg] = useState("");
  const [saving, setSaving] = useState(false);

  const handleAddWindow = (dayOfWeek = 0) => {
    setHours((prev) => [
      ...prev,
      {
        dayOfWeek,
        openTime: "",
        closeTime: "",
        spansMidnight: false,
        isActive: true,
      },
    ]);
  };

  const handleUpdateRow = (index, field, value) => {
    setHours((prev) =>
      prev.map((row, idx) =>
        idx === index ? { ...row, [field]: value } : row
      )
    );
  };

  const handleRemoveRow = (index) => {
    setHours((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setValidationErrors([]);
    setSubmitError("");
    setSubmitCode(null);
    setSuccessMsg("");

    const parsed = availabilityConfigSchema.safeParse({
      slotIntervalMinutes,
      hours,
    });

    const collectedErrors = [];
    if (!parsed.success) {
      for (const issue of parsed.error.issues) {
        const pathLabel =
          issue.path[0] === "hours" && typeof issue.path[1] === "number"
            ? `Row ${issue.path[1] + 1}: `
            : "";
        collectedErrors.push(`${pathLabel}${issue.message}`);
      }
    }

    const overlapErrors = validateOperatingHourWindows(hours);
    collectedErrors.push(...overlapErrors);

    if (collectedErrors.length > 0) {
      setValidationErrors([...new Set(collectedErrors)]);
      return;
    }

    setSaving(true);
    try {
      const payload = {
        slotIntervalMinutes: slotIntervalMinutes.trim()
          ? Number(slotIntervalMinutes.trim())
          : null,
        hours: hours.map((row) => ({
          dayOfWeek: Number(row.dayOfWeek),
          openTime: row.openTime,
          closeTime: row.closeTime,
          spansMidnight: Boolean(row.spansMidnight),
          isActive: Boolean(row.isActive),
        })),
      };
      const saved = await onSave(payload);
      if (saved) {
        const nextInterval =
          saved.slot_interval_minutes ?? saved.slotIntervalMinutes;
        if (nextInterval !== undefined) {
          setSlotIntervalMinutes(
            nextInterval != null ? String(nextInterval) : ""
          );
        }
        if (Array.isArray(saved.hours)) {
          setHours(
            saved.hours.map((row) => ({
              id: row.id,
              dayOfWeek: Number(row.day_of_week ?? row.dayOfWeek ?? 0),
              openTime: String(row.open_time ?? row.openTime ?? "").slice(0, 5),
              closeTime: String(row.close_time ?? row.closeTime ?? "").slice(0, 5),
              spansMidnight: Boolean(
                row.spans_midnight ?? row.spansMidnight ?? false
              ),
              isActive: row.is_active ?? row.isActive ?? true,
            }))
          );
        }
      }
      setSuccessMsg("Operating hours and slot interval saved successfully.");
    } catch (error) {
      setSubmitError(
        extractApiError(
          error,
          "Could not save availability configuration. Please try again."
        )
      );
      setSubmitCode(extractErrorCode(error));
    } finally {
      setSaving(false);
    }
  };

  const activeWindowCount = hours.filter((row) => row.isActive).length;

  return (
    <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-50 text-rose-600">
            <Clock size={20} />
          </div>
          <div>
            <h3 className="text-base font-semibold text-gray-900">
              Weekly Operating Hours & Slot Interval
            </h3>
            <p className="mt-1 text-xs text-gray-500">
              Configure recurring windows (Monday–Sunday) in{" "}
              <span className="font-semibold text-gray-800">
                {providerTimezone || "the provider's IANA timezone"}
              </span>
              . Multiple windows per day and overnight shifts are supported.
            </p>
          </div>
        </div>

        <StatusBadge
          variant={
            activeWindowCount > 0 && slotIntervalMinutes.trim()
              ? "active"
              : "unconfigured"
          }
        >
          {activeWindowCount > 0 && slotIntervalMinutes.trim()
            ? `${activeWindowCount} active window${activeWindowCount !== 1 ? "s" : ""}`
            : "Incomplete setup"}
        </StatusBadge>
      </div>

      {validationErrors.length > 0 && (
        <div className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-800" role="alert">
          <p className="font-semibold">Please fix the following issues:</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4">
            {validationErrors.map((err, idx) => (
              <li key={idx}>{err}</li>
            ))}
          </ul>
        </div>
      )}

      {submitError && (
        <div className="mt-4">
          <ErrorAlert message={submitError} code={submitCode} />
        </div>
      )}

      {successMsg && (
        <div className="mt-4">
          <ErrorAlert variant="success" message={successMsg} />
        </div>
      )}

      <form onSubmit={handleSubmit} className="mt-5 space-y-5" noValidate>
        <div className="max-w-xs">
          <label
            htmlFor="availability-slot-interval"
            className="mb-1.5 block text-xs font-medium text-gray-700"
          >
            Slot Generation Interval (minutes)
          </label>
          <input
            id="availability-slot-interval"
            type="number"
            min="1"
            step="1"
            value={slotIntervalMinutes}
            onChange={(event) => setSlotIntervalMinutes(event.target.value)}
            placeholder="Not configured"
            className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
          />
          {!slotIntervalMinutes.trim() && (
            <p className="mt-1 text-[11px] font-medium text-amber-700">
              Required before slots can be generated. No default is assumed.
            </p>
          )}
        </div>

        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-gray-800">
              Operating Windows
            </h4>
            <button
              type="button"
              onClick={() => handleAddWindow(0)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50"
            >
              <Plus size={14} /> Add Window
            </button>
          </div>

          {hours.length === 0 ? (
            <div className="rounded-xl border border-dashed border-amber-300 bg-amber-50/70 p-4 text-xs text-amber-900">
              No operating hours configured. This resource will not appear as
              available for bookings until at least one active window is saved.
            </div>
          ) : (
            <div className="space-y-2.5">
              {hours.map((row, index) => (
                <div
                  key={row.id || `new-${index}`}
                  className="grid grid-cols-1 gap-3 rounded-xl border border-gray-200 bg-gray-50/60 p-3 md:grid-cols-[1.2fr_1fr_1fr_auto_auto_auto] md:items-center"
                >
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-gray-500 md:hidden">
                      Day
                    </label>
                    <select
                      aria-label={`Row ${index + 1} day of week`}
                      value={row.dayOfWeek}
                      onChange={(event) =>
                        handleUpdateRow(
                          index,
                          "dayOfWeek",
                          Number(event.target.value)
                        )
                      }
                      className="w-full rounded-lg border border-gray-200 bg-white px-2.5 py-2 text-xs text-gray-800 outline-none focus:border-rose-400"
                    >
                      {DAY_OPTIONS.map((day) => (
                        <option key={day.value} value={day.value}>
                          {day.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-gray-500 md:hidden">
                      Open Time
                    </label>
                    <input
                      type="time"
                      aria-label={`Row ${index + 1} open time`}
                      value={row.openTime}
                      onChange={(event) =>
                        handleUpdateRow(index, "openTime", event.target.value)
                      }
                      className="w-full rounded-lg border border-gray-200 bg-white px-2.5 py-2 text-xs text-gray-800 outline-none focus:border-rose-400"
                    />
                  </div>

                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-gray-500 md:hidden">
                      Close Time
                    </label>
                    <input
                      type="time"
                      aria-label={`Row ${index + 1} close time`}
                      value={row.closeTime}
                      onChange={(event) =>
                        handleUpdateRow(index, "closeTime", event.target.value)
                      }
                      className="w-full rounded-lg border border-gray-200 bg-white px-2.5 py-2 text-xs text-gray-800 outline-none focus:border-rose-400"
                    />
                  </div>

                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-gray-700">
                    <input
                      type="checkbox"
                      checked={row.spansMidnight}
                      onChange={(event) =>
                        handleUpdateRow(
                          index,
                          "spansMidnight",
                          event.target.checked
                        )
                      }
                      className="h-4 w-4 accent-rose-600"
                    />
                    <Moon size={13} className="text-indigo-500" />
                    <span>Overnight</span>
                  </label>

                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-gray-700">
                    <input
                      type="checkbox"
                      checked={row.isActive}
                      onChange={(event) =>
                        handleUpdateRow(index, "isActive", event.target.checked)
                      }
                      className="h-4 w-4 accent-green-600"
                    />
                    <span>Active</span>
                  </label>

                  <button
                    type="button"
                    onClick={() => handleRemoveRow(index)}
                    aria-label={`Remove row ${index + 1}`}
                    className="inline-flex items-center justify-center rounded-lg p-2 text-gray-400 transition hover:bg-red-50 hover:text-red-600"
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-4">
          <p className="text-[11px] text-gray-500">
            Saving replaces this resource&apos;s operating-hour schedule
            atomically.
          </p>
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-xl bg-gray-900 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Save size={15} />
            {saving ? "Saving Schedule..." : "Save Operating Hours"}
          </button>
        </div>
      </form>
    </section>
  );
}

export default OperatingHoursEditor;
