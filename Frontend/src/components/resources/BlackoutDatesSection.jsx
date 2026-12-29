import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { CalendarOff, Plus, Trash2 } from "lucide-react";

import { blackoutFormSchema } from "../../schemas/resourceSchema";
import {
  formatInTimezone,
  isValidIanaTimezone,
  zonedDateTimeToUtcIso,
} from "../../utils/timezone";
import { extractApiError, extractErrorCode } from "../../services/api";
import ErrorAlert from "../common/ErrorAlert";
import ConfirmDialog from "../common/ConfirmDialog";

function OccurrenceSelector({
  idPrefix,
  label,
  occurrences,
  selectedFold,
  onSelect,
}) {
  if (!Array.isArray(occurrences) || occurrences.length < 2) return null;

  return (
    <fieldset className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
      <legend className="px-1 font-semibold">
        {label} occurs twice (DST fall-back) — choose occurrence
      </legend>
      <div className="mt-1.5 space-y-2">
        {occurrences.map((occ) => (
          <label
            key={occ.fold}
            htmlFor={`${idPrefix}-fold-${occ.fold}`}
            className="flex cursor-pointer items-start gap-2 rounded-lg border border-amber-200 bg-white px-3 py-2"
          >
            <input
              id={`${idPrefix}-fold-${occ.fold}`}
              type="radio"
              name={`${idPrefix}-fold`}
              checked={selectedFold === occ.fold}
              onChange={() => onSelect(occ.fold)}
              className="mt-0.5 h-4 w-4 accent-amber-700"
            />
            <span>
              <span className="font-semibold">
                {occ.fold === 0 ? "Earlier occurrence (fold=0)" : "Later occurrence (fold=1)"}:
              </span>{" "}
              {occ.label}
              <span className="block font-mono text-[11px] text-gray-500">
                UTC: {occ.iso}
              </span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function BlackoutDatesSection({
  blackouts = [],
  providerTimezone,
  onAdd,
  onDelete,
}) {
  const [submitError, setSubmitError] = useState("");
  const [submitCode, setSubmitCode] = useState(null);
  const [successMsg, setSuccessMsg] = useState("");
  const [startOccurrences, setStartOccurrences] = useState([]);
  const [endOccurrences, setEndOccurrences] = useState([]);
  const [startFold, setStartFold] = useState(null);
  const [endFold, setEndFold] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const hasValidTimezone = isValidIanaTimezone(providerTimezone);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(blackoutFormSchema),
    defaultValues: {
      blackoutStartLocal: "",
      blackoutEndLocal: "",
      reason: "",
    },
  });

  const resetDisambiguation = () => {
    setStartOccurrences([]);
    setEndOccurrences([]);
    setStartFold(null);
    setEndFold(null);
  };

  const startField = register("blackoutStartLocal", {
    onChange: () => {
      setStartOccurrences([]);
      setStartFold(null);
      setSubmitError("");
    },
  });

  const endField = register("blackoutEndLocal", {
    onChange: () => {
      setEndOccurrences([]);
      setEndFold(null);
      setSubmitError("");
    },
  });

  const handleCreate = async (formData) => {
    setSubmitError("");
    setSubmitCode(null);
    setSuccessMsg("");

    if (!hasValidTimezone) {
      setSubmitError(
        "Configure the provider's IANA timezone before adding blackout dates. Browser timezone is never used as a fallback."
      );
      return;
    }

    const startConv = zonedDateTimeToUtcIso(
      formData.blackoutStartLocal,
      providerTimezone,
      startFold
    );
    const endConv = zonedDateTimeToUtcIso(
      formData.blackoutEndLocal,
      providerTimezone,
      endFold
    );

    if (startConv.ambiguous) {
      setStartOccurrences(startConv.occurrences);
    } else {
      setStartOccurrences([]);
    }

    if (endConv.ambiguous) {
      setEndOccurrences(endConv.occurrences);
    } else {
      setEndOccurrences([]);
    }

    if (startConv.error) {
      setSubmitError(`Start time: ${startConv.error}`);
      return;
    }

    if (endConv.error) {
      setSubmitError(`End time: ${endConv.error}`);
      return;
    }

    if (new Date(endConv.iso).getTime() <= new Date(startConv.iso).getTime()) {
      setSubmitError("Blackout end date/time must be after the start date/time.");
      return;
    }

    try {
      const payload = {
        blackoutStartLocal: formData.blackoutStartLocal.trim(),
        blackoutEndLocal: formData.blackoutEndLocal.trim(),
        reason: formData.reason?.trim() || null,
        ...(startConv.ambiguous ? { startFold } : {}),
        ...(endConv.ambiguous ? { endFold } : {}),
      };
      await onAdd(payload);
      setSuccessMsg("Blackout period added.");
      resetDisambiguation();
      reset();
    } catch (error) {
      setSubmitError(
        extractApiError(error, "Could not add blackout period. Please try again.")
      );
      setSubmitCode(extractErrorCode(error));
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setSubmitError("");
    setSubmitCode(null);
    setSuccessMsg("");

    try {
      await onDelete(deleteTarget.id);
      setSuccessMsg("Blackout period removed.");
      setDeleteTarget(null);
    } catch (error) {
      setSubmitError(
        extractApiError(error, "Could not remove blackout period.")
      );
      setSubmitCode(extractErrorCode(error));
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gray-100 text-gray-700">
          <CalendarOff size={20} />
        </div>
        <div>
          <h3 className="text-base font-semibold text-gray-900">
            Blackout Dates & Maintenance Blocks
          </h3>
          <p className="mt-1 text-xs text-gray-500">
            Block holidays or partial-day maintenance windows. Times are entered,
            validated, and displayed strictly in{" "}
            <span className="font-semibold text-gray-800">
              {hasValidTimezone ? providerTimezone : "the configured provider timezone"}
            </span>{" "}
            and converted authoritatively to UTC by the server.
          </p>
        </div>
      </div>

      {!hasValidTimezone && (
        <div className="mt-4">
          <ErrorAlert
            variant="warning"
            title="Provider timezone required"
            message="Set a canonical IANA timezone on the Resources page before adding or converting blackout date ranges."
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
        onSubmit={handleSubmit(handleCreate)}
        className="mt-5 space-y-3 rounded-xl border border-gray-200 bg-gray-50/70 p-4"
        noValidate
      >
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_1fr_1.1fr_auto] lg:items-end">
          <div>
            <label
              htmlFor="blackout-start"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Start ({hasValidTimezone ? providerTimezone : "Provider TZ"})
            </label>
            <input
              id="blackout-start"
              type="datetime-local"
              disabled={!hasValidTimezone}
              {...startField}
              className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs text-gray-800 outline-none focus:border-rose-400 disabled:cursor-not-allowed disabled:bg-gray-100"
            />
            {errors.blackoutStartLocal && (
              <p className="mt-1 text-xs text-red-600">
                {errors.blackoutStartLocal.message}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="blackout-end"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              End ({hasValidTimezone ? providerTimezone : "Provider TZ"})
            </label>
            <input
              id="blackout-end"
              type="datetime-local"
              disabled={!hasValidTimezone}
              {...endField}
              className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs text-gray-800 outline-none focus:border-rose-400 disabled:cursor-not-allowed disabled:bg-gray-100"
            />
            {errors.blackoutEndLocal && (
              <p className="mt-1 text-xs text-red-600">
                {errors.blackoutEndLocal.message}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="blackout-reason"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Reason (optional)
            </label>
            <input
              id="blackout-reason"
              type="text"
              disabled={!hasValidTimezone}
              placeholder="e.g. Renovation, Holiday"
              {...register("reason")}
              className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs text-gray-800 outline-none focus:border-rose-400 disabled:cursor-not-allowed disabled:bg-gray-100"
            />
            {errors.reason && (
              <p className="mt-1 text-xs text-red-600">{errors.reason.message}</p>
            )}
          </div>

          <button
            type="submit"
            disabled={!hasValidTimezone || isSubmitting}
            className="inline-flex h-[34px] items-center justify-center gap-1.5 rounded-xl bg-gray-900 px-4 text-xs font-semibold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Plus size={14} />
            {isSubmitting ? "Adding..." : "Add Block"}
          </button>
        </div>

        <OccurrenceSelector
          idPrefix="blackout-start"
          label="Start time"
          occurrences={startOccurrences}
          selectedFold={startFold}
          onSelect={(foldValue) => {
            setStartFold(foldValue);
            setSubmitError("");
          }}
        />

        <OccurrenceSelector
          idPrefix="blackout-end"
          label="End time"
          occurrences={endOccurrences}
          selectedFold={endFold}
          onSelect={(foldValue) => {
            setEndFold(foldValue);
            setSubmitError("");
          }}
        />
      </form>

      <div className="mt-5">
        {blackouts.length === 0 ? (
          <p className="rounded-xl border border-dashed border-gray-200 py-6 text-center text-xs text-gray-500">
            No blackout periods configured for this resource.
          </p>
        ) : (
          <div className="divide-y divide-gray-100 rounded-xl border border-gray-200">
            {blackouts.map((block) => {
              const startIso = block.blackout_start || block.blackoutStart;
              const endIso = block.blackout_end || block.blackoutEnd;
              return (
                <div
                  key={block.id}
                  className="flex flex-wrap items-center justify-between gap-3 p-3.5"
                >
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-gray-900">
                      {formatInTimezone(startIso, providerTimezone)} —{" "}
                      {formatInTimezone(endIso, providerTimezone)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-gray-500">
                      UTC: {startIso} → {endIso}
                      {block.reason ? ` • ${block.reason}` : ""}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(block)}
                    className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-100"
                  >
                    <Trash2 size={13} /> Remove
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title="Remove blackout period?"
        message="This time range will become eligible for bookings again if it falls within the resource's active operating hours."
        confirmLabel="Remove Block"
        variant="danger"
        loading={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </section>
  );
}

export default BlackoutDatesSection;
