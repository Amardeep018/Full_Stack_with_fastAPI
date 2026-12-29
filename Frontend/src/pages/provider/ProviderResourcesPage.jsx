import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Plus,
  Edit3,
  Clock,
  Power,
  Layers,
  RefreshCw,
} from "lucide-react";

import {
  createMyResource,
  getMyProviderProfile,
  getMyResources,
  updateMyResource,
} from "../../services/providerApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import PageHeader from "../../components/common/PageHeader";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";
import ConfirmDialog from "../../components/common/ConfirmDialog";
import ProviderTimezoneCard from "../../components/resources/ProviderTimezoneCard";
import ResourceFormModal from "../../components/resources/ResourceFormModal";

function ProviderResourcesPage() {
  const [profile, setProfile] = useState(null);
  const [resources, setResources] = useState([]);
  const [loading, setLoading] = useState(true);
  const [profileError, setProfileError] = useState("");
  const [resourcesError, setResourcesError] = useState("");
  const [resourcesErrorCode, setResourcesErrorCode] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [actionSuccess, setActionSuccess] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionErrorCode, setActionErrorCode] = useState(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingResource, setEditingResource] = useState(null);
  const [toggleTarget, setToggleTarget] = useState(null);
  const [toggling, setToggling] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setProfileError("");
    setResourcesError("");
    setResourcesErrorCode(null);

    const [profileResult, resourcesResult] = await Promise.allSettled([
      getMyProviderProfile(),
      getMyResources(),
    ]);

    if (profileResult.status === "fulfilled") {
      setProfile(profileResult.value);
    } else {
      setProfile(null);
      setProfileError(
        extractApiError(
          profileResult.reason,
          "Could not load provider profile."
        )
      );
    }

    if (resourcesResult.status === "fulfilled") {
      const payload = resourcesResult.value;
      setResources(Array.isArray(payload) ? payload : payload?.items || []);
    } else {
      setResources([]);
      setResourcesError(
        extractApiError(
          resourcesResult.reason,
          "Could not load bookable resources. Verify the backend resource endpoints are available."
        )
      );
      setResourcesErrorCode(extractErrorCode(resourcesResult.reason));
    }

    setLoading(false);
  }, []);

  useEffect(() => {
    let active = true;

    async function initialLoad() {
      const [profileResult, resourcesResult] = await Promise.allSettled([
        getMyProviderProfile(),
        getMyResources(),
      ]);
      if (!active) return;

      if (profileResult.status === "fulfilled") {
        setProfile(profileResult.value);
      } else {
        setProfile(null);
        setProfileError(
          extractApiError(
            profileResult.reason,
            "Could not load provider profile."
          )
        );
      }

      if (resourcesResult.status === "fulfilled") {
        const payload = resourcesResult.value;
        setResources(Array.isArray(payload) ? payload : payload?.items || []);
      } else {
        setResources([]);
        setResourcesError(
          extractApiError(
            resourcesResult.reason,
            "Could not load bookable resources. Verify the backend resource endpoints are available."
          )
        );
        setResourcesErrorCode(extractErrorCode(resourcesResult.reason));
      }

      setLoading(false);
    }

    initialLoad();
    return () => {
      active = false;
    };
  }, []);

  const handleSaveResource = async (payload) => {
    setActionSuccess("");
    setActionError("");
    setActionErrorCode(null);

    if (editingResource?.id) {
      const updated = await updateMyResource(editingResource.id, payload);
      setResources((prev) =>
        prev.map((item) => (item.id === editingResource.id ? updated : item))
      );
      setActionSuccess(`Resource "${updated?.name || payload.name}" updated.`);
    } else {
      const created = await createMyResource(payload);
      setResources((prev) => [...prev, created]);
      setActionSuccess(`Resource "${created?.name || payload.name}" created.`);
    }
  };

  const handleConfirmToggle = async () => {
    if (!toggleTarget) return;
    const currentlyActive = Boolean(
      toggleTarget.is_active ?? toggleTarget.isActive
    );
    const nextActive = !currentlyActive;

    setToggling(true);
    setActionSuccess("");
    setActionError("");
    setActionErrorCode(null);

    try {
      const updated = await updateMyResource(toggleTarget.id, {
        isActive: nextActive,
      });
      setResources((prev) =>
        prev.map((item) => (item.id === toggleTarget.id ? updated : item))
      );
      setActionSuccess(
        `Resource "${toggleTarget.name}" ${nextActive ? "activated" : "deactivated"}.`
      );
      setToggleTarget(null);
    } catch (error) {
      setActionError(
        extractApiError(
          error,
          `Could not ${nextActive ? "activate" : "deactivate"} resource.`
        )
      );
      setActionErrorCode(extractErrorCode(error));
      setToggleTarget(null);
    } finally {
      setToggling(false);
    }
  };

  const filteredResources = resources.filter((item) => {
    const isActive = Boolean(item.is_active ?? item.isActive);
    if (statusFilter === "active") return isActive;
    if (statusFilter === "inactive") return !isActive;
    return true;
  });

  if (loading) {
    return <LoadingSpinner label="Loading resources and timezone..." fullHeight />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Bookable Resources"
        description="Manage your business timezone, teams, rooms, or units that accept parallel bookings."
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
                setEditingResource(null);
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
            >
              <Plus size={15} /> Add Resource
            </button>
          </>
        }
      />

      {profileError ? (
        <ErrorAlert
          title="Provider profile unavailable"
          message={profileError}
          onRetry={loadData}
        />
      ) : (
        <ProviderTimezoneCard
          currentTimezone={profile?.timezone || null}
          onUpdated={(updated) => setProfile(updated)}
        />
      )}

      {actionSuccess && <ErrorAlert variant="success" message={actionSuccess} />}
      {actionError && (
        <ErrorAlert message={actionError} code={actionErrorCode} />
      )}

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold text-gray-900">
            Your Resources ({resources.length})
          </h3>
          <div className="flex items-center gap-1 rounded-xl border border-gray-200 bg-white p-1">
            {["all", "active", "inactive"].map((filterKey) => (
              <button
                key={filterKey}
                type="button"
                onClick={() => setStatusFilter(filterKey)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold capitalize transition ${
                  statusFilter === filterKey
                    ? "bg-gray-900 text-white"
                    : "text-gray-600 hover:bg-gray-50"
                }`}
              >
                {filterKey}
              </button>
            ))}
          </div>
        </div>

        {resourcesError ? (
          <ErrorAlert
            title="Unable to load resources"
            message={resourcesError}
            code={resourcesErrorCode}
            onRetry={loadData}
          />
        ) : filteredResources.length === 0 ? (
          <EmptyState
            icon={Layers}
            title={
              resources.length === 0
                ? "No bookable resources yet"
                : "No resources match this filter"
            }
            description={
              resources.length === 0
                ? "Create your first resource (such as a hall, studio room, or service team) to configure operating hours and accept bookings."
                : "Try switching the status filter to view other resources."
            }
            action={
              resources.length === 0 ? (
                <button
                  type="button"
                  onClick={() => {
                    setEditingResource(null);
                    setModalOpen(true);
                  }}
                  className="inline-flex items-center gap-2 rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
                >
                  <Plus size={15} /> Add Resource
                </button>
              ) : null
            }
          />
        ) : (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {filteredResources.map((resource) => {
              const isActive = Boolean(resource.is_active ?? resource.isActive);
              const isDefault = Boolean(
                resource.is_default ?? resource.isDefault
              );
              const interval =
                resource.slot_interval_minutes ?? resource.slotIntervalMinutes;
              const linkedServices =
                resource.linked_service_count ?? resource.linkedServiceCount;
              const activeDays =
                resource.active_operating_days ?? resource.activeOperatingDays;

              return (
                <article
                  key={resource.id}
                  className={`rounded-2xl border bg-white p-5 shadow-sm transition hover:shadow-md ${
                    isActive ? "border-gray-200" : "border-gray-200 opacity-80"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h4 className="truncate text-base font-semibold text-gray-900">
                          {resource.name}
                        </h4>
                        {isDefault && (
                          <StatusBadge variant="default">Default</StatusBadge>
                        )}
                        <StatusBadge variant={isActive ? "active" : "inactive"}>
                          {isActive ? "Active" : "Inactive"}
                        </StatusBadge>
                      </div>
                      <p className="mt-1 text-xs text-gray-500">
                        Type:{" "}
                        <span className="font-medium text-gray-700">
                          {resource.resource_type || resource.resourceType || "—"}
                        </span>
                      </p>
                    </div>
                  </div>

                  {resource.description && (
                    <p className="mt-3 text-xs leading-5 text-gray-600">
                      {resource.description}
                    </p>
                  )}

                  <div className="mt-4 flex flex-wrap gap-2">
                    <StatusBadge
                      variant={interval ? "neutral" : "unconfigured"}
                    >
                      {interval
                        ? `Slot interval: ${interval} min`
                        : "Interval not configured"}
                    </StatusBadge>
                    {linkedServices != null && (
                      <StatusBadge variant="neutral">
                        {linkedServices} service
                        {linkedServices !== 1 ? "s" : ""}
                      </StatusBadge>
                    )}
                    {activeDays != null && (
                      <StatusBadge
                        variant={activeDays > 0 ? "neutral" : "unconfigured"}
                      >
                        {activeDays > 0
                          ? `${activeDays} operating day${activeDays !== 1 ? "s" : ""}`
                          : "Hours not configured"}
                      </StatusBadge>
                    )}
                  </div>

                  <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-gray-100 pt-4">
                    <Link
                      to={`/dashboard/resources/${resource.id}/availability`}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-100"
                    >
                      <Clock size={14} /> Manage Availability
                    </Link>

                    <button
                      type="button"
                      onClick={() => {
                        setEditingResource(resource);
                        setModalOpen(true);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50"
                    >
                      <Edit3 size={14} /> Edit
                    </button>

                    <button
                      type="button"
                      onClick={() => setToggleTarget(resource)}
                      className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                        isActive
                          ? "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100"
                          : "border-green-200 bg-green-50 text-green-700 hover:bg-green-100"
                      }`}
                    >
                      <Power size={14} />
                      {isActive ? "Deactivate" : "Activate"}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <ResourceFormModal
        isOpen={modalOpen}
        resource={editingResource}
        onClose={() => {
          setModalOpen(false);
          setEditingResource(null);
        }}
        onSubmit={handleSaveResource}
      />

      <ConfirmDialog
        isOpen={Boolean(toggleTarget)}
        title={
          (toggleTarget?.is_active ?? toggleTarget?.isActive)
            ? `Deactivate "${toggleTarget?.name}"?`
            : `Activate "${toggleTarget?.name}"?`
        }
        message={
          (toggleTarget?.is_active ?? toggleTarget?.isActive)
            ? "Deactivating preserves all historical bookings and frees the resource name for reuse, while blocking any new bookings for this resource."
            : "Activating makes this resource eligible for new bookings again (provided its timezone, slot interval, and operating hours are configured)."
        }
        confirmLabel={
          (toggleTarget?.is_active ?? toggleTarget?.isActive)
            ? "Deactivate"
            : "Activate"
        }
        variant={
          (toggleTarget?.is_active ?? toggleTarget?.isActive)
            ? "warning"
            : "primary"
        }
        loading={toggling}
        onConfirm={handleConfirmToggle}
        onCancel={() => setToggleTarget(null)}
      />
    </div>
  );
}

export default ProviderResourcesPage;
