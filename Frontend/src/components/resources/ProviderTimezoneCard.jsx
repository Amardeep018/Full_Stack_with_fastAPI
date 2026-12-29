import { useEffect, useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Globe, Search, Save } from "lucide-react";

import { getCanonicalTimezones } from "../../utils/timezone";
import { timezoneSchema } from "../../schemas/resourceSchema";
import { updateMyProviderTimezone } from "../../services/providerApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import StatusBadge from "../common/StatusBadge";
import ErrorAlert from "../common/ErrorAlert";

function ProviderTimezoneCard({ currentTimezone, onUpdated }) {
  const [filterText, setFilterText] = useState("");
  const [submitError, setSubmitError] = useState("");
  const [submitCode, setSubmitCode] = useState(null);
  const [successMsg, setSuccessMsg] = useState("");

  const allTimezones = useMemo(() => getCanonicalTimezones(), []);

  const {
    register,
    control,
    setValue,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(timezoneSchema),
    defaultValues: {
      timezone: currentTimezone || "",
    },
  });

  useEffect(() => {
    setValue("timezone", currentTimezone || "");
  }, [currentTimezone, setValue]);

  const selectedValue = useWatch({ control, name: "timezone" });

  const filteredTimezones = useMemo(() => {
    const query = filterText.trim().toLowerCase();
    if (!query) return allTimezones;
    const matches = allTimezones.filter((tz) =>
      tz.toLowerCase().includes(query)
    );
    if (selectedValue && !matches.includes(selectedValue)) {
      return [selectedValue, ...matches];
    }
    return matches;
  }, [allTimezones, filterText, selectedValue]);

  const onSubmit = async (formData) => {
    setSubmitError("");
    setSubmitCode(null);
    setSuccessMsg("");

    try {
      const updated = await updateMyProviderTimezone(formData.timezone);
      setSuccessMsg(`Provider timezone saved as ${updated?.timezone || formData.timezone}.`);
      onUpdated?.(updated);
    } catch (error) {
      setSubmitError(
        extractApiError(
          error,
          "Could not update provider timezone. Please try again."
        )
      );
      setSubmitCode(extractErrorCode(error));
    }
  };

  return (
    <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-50 text-rose-600">
            <Globe size={20} />
          </div>
          <div>
            <h3 className="text-base font-semibold text-gray-900">
              Business Timezone (IANA)
            </h3>
            <p className="mt-1 text-xs text-gray-500">
              All operating hours, blackout ranges, and booking start dates are
              interpreted in this canonical IANA timezone.
            </p>
          </div>
        </div>

        <StatusBadge variant={currentTimezone ? "active" : "unconfigured"}>
          {currentTimezone ? currentTimezone : "Not configured"}
        </StatusBadge>
      </div>

      {!currentTimezone && (
        <div className="mt-4">
          <ErrorAlert
            variant="warning"
            title="Timezone required"
            message="No provider timezone is configured yet. Availability generation and blackout date conversion require an explicit IANA timezone (the browser timezone is never assumed)."
          />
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

      <form
        onSubmit={handleSubmit(onSubmit)}
        className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-[1fr_1.4fr_auto] md:items-end"
        noValidate
      >
        <div>
          <label
            htmlFor="tz-filter"
            className="mb-1.5 block text-xs font-medium text-gray-700"
          >
            Filter Timezones
          </label>
          <div className="relative">
            <Search
              size={15}
              className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
            />
            <input
              id="tz-filter"
              type="text"
              value={filterText}
              onChange={(event) => setFilterText(event.target.value)}
              placeholder="e.g. Kolkata, London, New_York"
              className="w-full rounded-xl border border-gray-200 bg-gray-50 py-2.5 pl-9 pr-3 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:bg-white focus:ring-2 focus:ring-rose-100"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="provider-timezone"
            className="mb-1.5 block text-xs font-medium text-gray-700"
          >
            Canonical IANA Timezone
          </label>
          <select
            id="provider-timezone"
            {...register("timezone")}
            className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
          >
            <option value="">Select IANA timezone...</option>
            {filteredTimezones.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
          {errors.timezone && (
            <p className="mt-1 text-xs text-red-600">
              {errors.timezone.message}
            </p>
          )}
        </div>

        <button
          type="submit"
          disabled={isSubmitting}
          className="inline-flex h-[42px] items-center justify-center gap-2 rounded-xl bg-gray-900 px-4 text-xs font-semibold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Save size={15} />
          {isSubmitting ? "Saving..." : "Save Timezone"}
        </button>
      </form>
    </section>
  );
}

export default ProviderTimezoneCard;
