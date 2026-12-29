import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { X } from "lucide-react";

import { resourceSchema } from "../../schemas/resourceSchema";
import { extractApiError, extractErrorCode } from "../../services/api";
import ErrorAlert from "../common/ErrorAlert";

function ResourceFormModal({ isOpen, resource = null, onClose, onSubmit }) {
  if (!isOpen) return null;

  return (
    <ResourceFormModalContent
      key={resource?.id || "new-resource"}
      resource={resource}
      onClose={onClose}
      onSubmit={onSubmit}
    />
  );
}

function ResourceFormModalContent({ resource, onClose, onSubmit }) {
  const isEditing = Boolean(resource?.id);
  const [submitError, setSubmitError] = useState("");
  const [submitCode, setSubmitCode] = useState(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(resourceSchema),
    defaultValues: {
      name: resource?.name || "",
      resourceType: resource?.resource_type || resource?.resourceType || "",
      description: resource?.description || "",
      slotIntervalMinutes:
        resource?.slot_interval_minutes != null
          ? String(resource.slot_interval_minutes)
          : resource?.slotIntervalMinutes != null
            ? String(resource.slotIntervalMinutes)
            : "",
    },
  });

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === "Escape" && !isSubmitting) {
        onClose?.();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isSubmitting, onClose]);

  const handleFormSubmit = async (formData) => {
    setSubmitError("");
    setSubmitCode(null);

    const payload = {
      name: formData.name.trim(),
      resourceType: formData.resourceType.trim(),
      description: formData.description?.trim() || null,
      slotIntervalMinutes: formData.slotIntervalMinutes
        ? Number(formData.slotIntervalMinutes)
        : null,
    };

    try {
      await onSubmit(payload);
      onClose?.();
    } catch (error) {
      setSubmitError(
        extractApiError(
          error,
          `Could not ${isEditing ? "update" : "create"} resource. Please try again.`
        )
      );
      setSubmitCode(extractErrorCode(error));
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="resource-modal-title"
    >
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-gray-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3
              id="resource-modal-title"
              className="text-lg font-semibold text-gray-900"
            >
              {isEditing ? "Edit Resource" : "Add Bookable Resource"}
            </h3>
            <p className="mt-1 text-xs text-gray-500">
              Each resource tracks its own operating hours, blackouts, and
              non-overlapping bookings.
            </p>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
          >
            <X size={18} />
          </button>
        </div>

        {submitError && (
          <div className="mt-4">
            <ErrorAlert message={submitError} code={submitCode} />
          </div>
        )}

        <form
          onSubmit={handleSubmit(handleFormSubmit)}
          className="mt-5 space-y-4"
          noValidate
        >
          <div>
            <label
              htmlFor="resource-name"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Resource Name *
            </label>
            <input
              id="resource-name"
              type="text"
              placeholder="e.g. Grand Ballroom, Photography Team A"
              {...register("name")}
              className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            {errors.name && (
              <p className="mt-1 text-xs text-red-600">{errors.name.message}</p>
            )}
          </div>

          <div>
            <label
              htmlFor="resource-type"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Resource Type *
            </label>
            <input
              id="resource-type"
              type="text"
              placeholder="e.g. hall, team, room, equipment"
              {...register("resourceType")}
              className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            {errors.resourceType && (
              <p className="mt-1 text-xs text-red-600">
                {errors.resourceType.message}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="resource-interval"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Slot Generation Interval (minutes)
            </label>
            <input
              id="resource-interval"
              type="number"
              min="1"
              step="1"
              placeholder="Leave blank if not configured yet"
              {...register("slotIntervalMinutes")}
              className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            <p className="mt-1 text-[11px] text-gray-500">
              How often available start times appear in the slot selector. No
              default interval is assumed.
            </p>
            {errors.slotIntervalMinutes && (
              <p className="mt-1 text-xs text-red-600">
                {errors.slotIntervalMinutes.message}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="resource-description"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Description
            </label>
            <textarea
              id="resource-description"
              rows={3}
              placeholder="Optional details about capacity, equipment, or team scope..."
              {...register("description")}
              className="w-full resize-none rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none transition focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            {errors.description && (
              <p className="mt-1 text-xs text-red-600">
                {errors.description.message}
              </p>
            )}
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={onClose}
              className="rounded-xl border border-gray-200 bg-white px-4 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSubmitting
                ? "Saving..."
                : isEditing
                  ? "Save Changes"
                  : "Create Resource"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default ResourceFormModal;
