import { useCallback, useEffect, useState } from "react";
import { useForm, useWatch, Controller } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import {
  Plus,
  Edit3,
  Trash2,
  Store,
  RefreshCw,
  X,
  AlertTriangle,
} from "lucide-react";

import {
  createService,
  deleteService,
  getCategories,
  getMyResources,
  getMyServices,
  updateService,
} from "../../services/providerApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import { SERVICE_CATEGORIES, serviceSchema } from "../../schemas/serviceSchema";
import PageHeader from "../../components/common/PageHeader";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";
import ConfirmDialog from "../../components/common/ConfirmDialog";
import ServiceResourcesSelector from "../../components/resources/ServiceResourcesSelector";

function formatInr(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(num);
}

function getServiceResourceIds(service) {
  if (Array.isArray(service?.resource_ids)) return service.resource_ids;
  if (Array.isArray(service?.resourceIds)) return service.resourceIds;
  return [];
}

function isServiceBookable(service, resourcesById) {
  const isActive = Boolean(service?.is_active ?? service?.isActive);
  const duration = service?.duration_minutes ?? service?.durationMinutes;
  const assignedIds = getServiceResourceIds(service);
  const hasActiveAssignedResource = assignedIds.some((id) => {
    const res = resourcesById.get(id);
    if (!res) return false;
    return Boolean(res.is_active ?? res.isActive);
  });

  return isActive && Number(duration) > 0 && hasActiveAssignedResource;
}

function ServiceFormModal({
  isOpen,
  service = null,
  categories = SERVICE_CATEGORIES,
  resources = [],
  onClose,
  onSubmit,
}) {
  if (!isOpen) return null;

  return (
    <ServiceFormModalContent
      key={service?.id || "new-service"}
      service={service}
      categories={categories}
      resources={resources}
      onClose={onClose}
      onSubmit={onSubmit}
    />
  );
}

function ServiceFormModalContent({
  service,
  categories,
  resources,
  onClose,
  onSubmit,
}) {
  const isEditing = Boolean(service?.id);
  const [submitError, setSubmitError] = useState("");
  const [submitCode, setSubmitCode] = useState(null);

  const {
    register,
    control,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(serviceSchema),
    defaultValues: {
      title: service?.title || "",
      category: service?.category || "",
      description: service?.description || "",
      price: service?.price != null ? String(service.price) : "",
      durationMinutes:
        service?.duration_minutes != null
          ? String(service.duration_minutes)
          : service?.durationMinutes != null
            ? String(service.durationMinutes)
            : "",
      resourceIds: getServiceResourceIds(service),
      isActive: service ? Boolean(service.is_active ?? service.isActive) : true,
    },
  });

  const watchedDuration = useWatch({ control, name: "durationMinutes" });
  const watchedResourceIds = useWatch({ control, name: "resourceIds" });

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
      title: formData.title.trim(),
      category: formData.category,
      description: formData.description?.trim() || null,
      price: Number(formData.price),
      durationMinutes: formData.durationMinutes
        ? Number(formData.durationMinutes)
        : null,
      resourceIds: formData.resourceIds,
      ...(isEditing ? { isActive: formData.isActive } : {}),
    };

    try {
      await onSubmit(payload);
      onClose?.();
    } catch (error) {
      setSubmitError(
        extractApiError(
          error,
          `Could not ${isEditing ? "update" : "create"} service. Please try again.`
        )
      );
      setSubmitCode(extractErrorCode(error));
    }
  };

  const missingDuration = !watchedDuration || Number(watchedDuration) <= 0;
  const resourcesById = new Map(resources.map((res) => [res.id, res]));
  const hasActiveAssignedResource = (watchedResourceIds || []).some((id) => {
    const res = resourcesById.get(id);
    return Boolean(res && (res.is_active ?? res.isActive));
  });
  const missingResources = !hasActiveAssignedResource;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="service-modal-title"
    >
      <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-gray-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3
              id="service-modal-title"
              className="text-lg font-semibold text-gray-900"
            >
              {isEditing ? "Edit Service" : "Create Service"}
            </h3>
            <p className="mt-1 text-xs text-gray-500">
              Authoritative pricing and ownership are always enforced by the
              server during booking checkout.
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

        {(missingDuration || missingResources) && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <div className="flex items-start gap-2">
              <AlertTriangle size={15} className="mt-0.5 shrink-0" />
              <div>
                <p className="font-semibold">This service will be Not Bookable</p>
                <p className="mt-0.5">
                  {[
                    missingDuration ? "duration is not configured" : null,
                    missingResources ? "no active resource is assigned" : null,
                  ]
                    .filter(Boolean)
                    .join(" and ")}
                  . You can still save it as a draft.
                </p>
              </div>
            </div>
          </div>
        )}

        <form
          onSubmit={handleSubmit(handleFormSubmit)}
          className="mt-5 space-y-4"
          noValidate
        >
          <div>
            <label
              htmlFor="service-title"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Service Title *
            </label>
            <input
              id="service-title"
              type="text"
              placeholder="e.g. Full-Day Wedding Photography"
              {...register("title")}
              className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            {errors.title && (
              <p className="mt-1 text-xs text-red-600">{errors.title.message}</p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="service-category"
                className="mb-1.5 block text-xs font-medium text-gray-700"
              >
                Category *
              </label>
              <select
                id="service-category"
                {...register("category")}
                className="w-full rounded-xl border border-gray-200 bg-white px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
              >
                <option value="">Select category...</option>
                {categories.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
              {errors.category && (
                <p className="mt-1 text-xs text-red-600">
                  {errors.category.message}
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="service-price"
                className="mb-1.5 block text-xs font-medium text-gray-700"
              >
                Listed Price (INR) *
              </label>
              <input
                id="service-price"
                type="number"
                min="0"
                step="0.01"
                placeholder="e.g. 45000"
                {...register("price")}
                className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
              />
              {errors.price && (
                <p className="mt-1 text-xs text-red-600">
                  {errors.price.message}
                </p>
              )}
            </div>
          </div>

          <div>
            <label
              htmlFor="service-duration"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Duration (minutes)
            </label>
            <input
              id="service-duration"
              type="number"
              min="1"
              step="1"
              placeholder="Leave blank if not configured yet"
              {...register("durationMinutes")}
              className="w-full rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            <p className="mt-1 text-[11px] text-gray-500">
              No default duration is invented. Bookings require an exact match
              to this duration.
            </p>
            {errors.durationMinutes && (
              <p className="mt-1 text-xs text-red-600">
                {errors.durationMinutes.message}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="service-description"
              className="mb-1.5 block text-xs font-medium text-gray-700"
            >
              Description
            </label>
            <textarea
              id="service-description"
              rows={3}
              placeholder="Describe what is included in this service package..."
              {...register("description")}
              className="w-full resize-none rounded-xl border border-gray-200 px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
            />
            {errors.description && (
              <p className="mt-1 text-xs text-red-600">
                {errors.description.message}
              </p>
            )}
          </div>

          <div>
            <p className="mb-2 text-xs font-medium text-gray-700">
              Eligible Active Resources
            </p>
            <Controller
              name="resourceIds"
              control={control}
              render={({ field }) => (
                <ServiceResourcesSelector
                  resources={resources}
                  selectedIds={field.value}
                  onChange={field.onChange}
                  disabled={isSubmitting}
                />
              )}
            />
          </div>

          {isEditing && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-gray-700">
              <input
                type="checkbox"
                {...register("isActive")}
                className="h-4 w-4 accent-green-600"
              />
              <span>Service is active</span>
            </label>
          )}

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
                  : "Create Service"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function ProviderServicesPage() {
  const [services, setServices] = useState([]);
  const [resources, setResources] = useState([]);
  const [categories, setCategories] = useState(SERVICE_CATEGORIES);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [loadErrorCode, setLoadErrorCode] = useState(null);
  const [actionSuccess, setActionSuccess] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionErrorCode, setActionErrorCode] = useState(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingService, setEditingService] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    setLoadErrorCode(null);

    const [servicesRes, resourcesRes, categoriesRes] =
      await Promise.allSettled([
        getMyServices(),
        getMyResources(),
        getCategories(),
      ]);

    const errors = [];
    let firstCode = null;

    if (servicesRes.status === "fulfilled") {
      const payload = servicesRes.value;
      setServices(Array.isArray(payload) ? payload : payload?.items || []);
    } else {
      setServices([]);
      errors.push(
        `Services: ${extractApiError(servicesRes.reason, "Failed to load your services.")}`
      );
      firstCode = firstCode || extractErrorCode(servicesRes.reason);
    }

    if (resourcesRes.status === "fulfilled") {
      const payload = resourcesRes.value;
      setResources(Array.isArray(payload) ? payload : payload?.items || []);
    } else {
      setResources([]);
      errors.push(
        `Resources: ${extractApiError(resourcesRes.reason, "Failed to load bookable resources.")}`
      );
      firstCode = firstCode || extractErrorCode(resourcesRes.reason);
    }

    if (
      categoriesRes.status === "fulfilled" &&
      Array.isArray(categoriesRes.value?.categories) &&
      categoriesRes.value.categories.length > 0
    ) {
      setCategories(categoriesRes.value.categories);
    }

    if (errors.length > 0) {
      setLoadError(errors.join(" "));
      setLoadErrorCode(firstCode);
    }

    setLoading(false);
  }, []);

  useEffect(() => {
    let active = true;

    async function initialLoad() {
      const [servicesRes, resourcesRes, categoriesRes] =
        await Promise.allSettled([
          getMyServices(),
          getMyResources(),
          getCategories(),
        ]);
      if (!active) return;

      const errors = [];
      let firstCode = null;

      if (servicesRes.status === "fulfilled") {
        const payload = servicesRes.value;
        setServices(Array.isArray(payload) ? payload : payload?.items || []);
      } else {
        setServices([]);
        errors.push(
          `Services: ${extractApiError(servicesRes.reason, "Failed to load your services.")}`
        );
        firstCode = firstCode || extractErrorCode(servicesRes.reason);
      }

      if (resourcesRes.status === "fulfilled") {
        const payload = resourcesRes.value;
        setResources(Array.isArray(payload) ? payload : payload?.items || []);
      } else {
        setResources([]);
        errors.push(
          `Resources: ${extractApiError(resourcesRes.reason, "Failed to load bookable resources.")}`
        );
        firstCode = firstCode || extractErrorCode(resourcesRes.reason);
      }

      if (
        categoriesRes.status === "fulfilled" &&
        Array.isArray(categoriesRes.value?.categories) &&
        categoriesRes.value.categories.length > 0
      ) {
        setCategories(categoriesRes.value.categories);
      }

      if (errors.length > 0) {
        setLoadError(errors.join(" "));
        setLoadErrorCode(firstCode);
      }

      setLoading(false);
    }

    initialLoad();
    return () => {
      active = false;
    };
  }, []);

  const handleSaveService = async (payload) => {
    setActionSuccess("");
    setActionError("");
    setActionErrorCode(null);

    if (editingService?.id) {
      const updated = await updateService(editingService.id, payload);
      setServices((prev) =>
        prev.map((item) => (item.id === editingService.id ? updated : item))
      );
      setActionSuccess(`Service "${updated?.title || payload.title}" updated.`);
    } else {
      const created = await createService(payload);
      setServices((prev) => [created, ...prev]);
      setActionSuccess(`Service "${created?.title || payload.title}" created.`);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setActionSuccess("");
    setActionError("");
    setActionErrorCode(null);

    try {
      await deleteService(deleteTarget.id);
      setServices((prev) => prev.filter((item) => item.id !== deleteTarget.id));
      setActionSuccess(`Service "${deleteTarget.title}" deleted.`);
      setDeleteTarget(null);
    } catch (error) {
      setActionError(
        extractApiError(error, "Could not delete service. Please try again.")
      );
      setActionErrorCode(extractErrorCode(error));
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  };

  if (loading) {
    return <LoadingSpinner label="Loading services..." fullHeight />;
  }

  const resourcesById = new Map(resources.map((res) => [res.id, res]));

  return (
    <div className="space-y-6">
      <PageHeader
        title="My Services"
        description="Manage your active and inactive service packages, durations, and assigned resources."
        actions={
          <>
            <button
              type="button"
              onClick={loadData}
              className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 shadow-sm transition hover:bg-gray-50"
            >
              <RefreshCw size={14} /> Refresh
            </button>
            <button
              type="button"
              onClick={() => {
                setEditingService(null);
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
            >
              <Plus size={15} /> Add Service
            </button>
          </>
        }
      />

      {loadError && (
        <ErrorAlert
          title="Unable to load complete service data"
          message={loadError}
          code={loadErrorCode}
          onRetry={loadData}
        />
      )}

      {actionSuccess && <ErrorAlert variant="success" message={actionSuccess} />}
      {actionError && (
        <ErrorAlert message={actionError} code={actionErrorCode} />
      )}

      {!loadError && services.length === 0 ? (
        <EmptyState
          icon={Store}
          title="No services listed yet"
          description="Add your first service package with a duration and assigned resource to start accepting time-slot bookings."
          action={
            <button
              type="button"
              onClick={() => {
                setEditingService(null);
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
            >
              <Plus size={15} /> Add Service
            </button>
          }
        />
      ) : services.length > 0 ? (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {services.map((service) => {
            const isActive = Boolean(service.is_active ?? service.isActive);
            const duration =
              service.duration_minutes ?? service.durationMinutes;
            const assignedIds = getServiceResourceIds(service);
            const bookable = isServiceBookable(service, resourcesById);
            const missingDuration = !duration || Number(duration) <= 0;
            const missingResource = !assignedIds.some((id) =>
              Boolean(
                resourcesById.get(id)?.is_active ??
                  resourcesById.get(id)?.isActive
              )
            );

            return (
              <article
                key={service.id}
                className={`rounded-2xl border bg-white p-5 shadow-sm ${
                  isActive ? "border-gray-200" : "border-gray-200 opacity-80"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h4 className="truncate text-base font-semibold text-gray-900">
                      {service.title}
                    </h4>
                    <p className="mt-1 text-xs text-gray-500">
                      {service.category} •{" "}
                      <span className="font-semibold text-gray-900">
                        {formatInr(service.price)}
                      </span>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge variant={isActive ? "active" : "inactive"}>
                      {isActive ? "Active" : "Inactive"}
                    </StatusBadge>
                    <StatusBadge variant={bookable ? "bookable" : "unbookable"}>
                      {bookable ? "Bookable" : "Not Bookable"}
                    </StatusBadge>
                  </div>
                </div>

                {service.description && (
                  <p className="mt-3 text-xs leading-5 text-gray-600">
                    {service.description}
                  </p>
                )}

                <div className="mt-4 flex flex-wrap gap-2">
                  <StatusBadge
                    variant={missingDuration ? "unconfigured" : "neutral"}
                  >
                    {missingDuration
                      ? "Duration not configured"
                      : `${duration} min`}
                  </StatusBadge>

                  {assignedIds.length === 0 ? (
                    <StatusBadge variant="unconfigured">
                      No resources assigned
                    </StatusBadge>
                  ) : (
                    assignedIds.map((resId) => {
                      const res = resourcesById.get(resId);
                      const resActive = Boolean(
                        res?.is_active ?? res?.isActive
                      );
                      return (
                        <StatusBadge
                          key={resId}
                          variant={res && resActive ? "default" : "inactive"}
                        >
                          {res ? res.name : "Unknown resource"}
                          {res && !resActive ? " (inactive)" : ""}
                        </StatusBadge>
                      );
                    })
                  )}
                </div>

                {(!bookable && (missingDuration || missingResource)) && (
                  <p className="mt-3 text-[11px] text-amber-800">
                    Needs{" "}
                    {[
                      missingDuration ? "a valid duration" : null,
                      missingResource
                        ? "at least one active assigned resource"
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" and ")}{" "}
                    before accepting bookings.
                  </p>
                )}

                <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-gray-100 pt-4">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingService(service);
                      setModalOpen(true);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50"
                  >
                    <Edit3 size={14} /> Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(service)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 transition hover:bg-red-100"
                  >
                    <Trash2 size={14} /> Delete
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      ) : null}

      <ServiceFormModal
        isOpen={modalOpen}
        service={editingService}
        categories={categories}
        resources={resources}
        onClose={() => {
          setModalOpen(false);
          setEditingService(null);
        }}
        onSubmit={handleSaveService}
      />

      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title={`Delete "${deleteTarget?.title}"?`}
        message="Historical bookings keep their recorded amount and provider link (service_id is set to NULL on delete)."
        confirmLabel="Delete Service"
        variant="danger"
        loading={deleting}
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}

export default ProviderServicesPage;
