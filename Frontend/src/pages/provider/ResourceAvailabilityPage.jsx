import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, RefreshCw } from "lucide-react";

import {
  createResourceBlackout,
  deleteResourceBlackout,
  getMyProviderProfile,
  getMyResourceById,
  getResourceAvailability,
  getResourceBlackouts,
  saveResourceAvailability,
} from "../../services/providerApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import PageHeader from "../../components/common/PageHeader";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";
import OperatingHoursEditor from "../../components/resources/OperatingHoursEditor";
import BlackoutDatesSection from "../../components/resources/BlackoutDatesSection";

function ResourceAvailabilityPage() {
  const { resourceId } = useParams();

  const [profile, setProfile] = useState(null);
  const [resource, setResource] = useState(null);
  const [availability, setAvailability] = useState(null);
  const [blackouts, setBlackouts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [loadErrorCode, setLoadErrorCode] = useState(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    setLoadErrorCode(null);

    const [profileRes, resourceRes, availRes, blackoutsRes] =
      await Promise.allSettled([
        getMyProviderProfile(),
        getMyResourceById(resourceId),
        getResourceAvailability(resourceId),
        getResourceBlackouts(resourceId),
      ]);

    const errors = [];
    let firstCode = null;

    if (profileRes.status === "fulfilled") {
      setProfile(profileRes.value);
    } else {
      errors.push(
        `Profile: ${extractApiError(profileRes.reason, "Failed to load provider profile.")}`
      );
      firstCode = firstCode || extractErrorCode(profileRes.reason);
    }

    if (resourceRes.status === "fulfilled") {
      setResource(resourceRes.value);
    } else {
      setResource(null);
      errors.push(
        `Resource: ${extractApiError(resourceRes.reason, "Failed to load resource details.")}`
      );
      firstCode = firstCode || extractErrorCode(resourceRes.reason);
    }

    if (availRes.status === "fulfilled") {
      setAvailability(availRes.value);
    } else {
      setAvailability(null);
      errors.push(
        `Availability: ${extractApiError(availRes.reason, "Failed to load operating hours.")}`
      );
      firstCode = firstCode || extractErrorCode(availRes.reason);
    }

    if (blackoutsRes.status === "fulfilled") {
      const payload = blackoutsRes.value;
      setBlackouts(Array.isArray(payload) ? payload : payload?.items || []);
    } else {
      setBlackouts([]);
      errors.push(
        `Blackouts: ${extractApiError(blackoutsRes.reason, "Failed to load blackout periods.")}`
      );
      firstCode = firstCode || extractErrorCode(blackoutsRes.reason);
    }

    if (errors.length > 0) {
      setLoadError(errors.join(" "));
      setLoadErrorCode(firstCode);
    }

    setLoading(false);
  }, [resourceId]);

  useEffect(() => {
    let active = true;

    async function initialLoad() {
      const [profileRes, resourceRes, availRes, blackoutsRes] =
        await Promise.allSettled([
          getMyProviderProfile(),
          getMyResourceById(resourceId),
          getResourceAvailability(resourceId),
          getResourceBlackouts(resourceId),
        ]);
      if (!active) return;

      const errors = [];
      let firstCode = null;

      if (profileRes.status === "fulfilled") {
        setProfile(profileRes.value);
      } else {
        errors.push(
          `Profile: ${extractApiError(profileRes.reason, "Failed to load provider profile.")}`
        );
        firstCode = firstCode || extractErrorCode(profileRes.reason);
      }

      if (resourceRes.status === "fulfilled") {
        setResource(resourceRes.value);
      } else {
        setResource(null);
        errors.push(
          `Resource: ${extractApiError(resourceRes.reason, "Failed to load resource details.")}`
        );
        firstCode = firstCode || extractErrorCode(resourceRes.reason);
      }

      if (availRes.status === "fulfilled") {
        setAvailability(availRes.value);
      } else {
        setAvailability(null);
        errors.push(
          `Availability: ${extractApiError(availRes.reason, "Failed to load operating hours.")}`
        );
        firstCode = firstCode || extractErrorCode(availRes.reason);
      }

      if (blackoutsRes.status === "fulfilled") {
        const payload = blackoutsRes.value;
        setBlackouts(Array.isArray(payload) ? payload : payload?.items || []);
      } else {
        setBlackouts([]);
        errors.push(
          `Blackouts: ${extractApiError(blackoutsRes.reason, "Failed to load blackout periods.")}`
        );
        firstCode = firstCode || extractErrorCode(blackoutsRes.reason);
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
  }, [resourceId]);

  const handleSaveAvailability = async (payload) => {
    const saved = await saveResourceAvailability(resourceId, payload);
    setAvailability(saved);
    if (saved?.slot_interval_minutes !== undefined || saved?.slotIntervalMinutes !== undefined) {
      setResource((prev) =>
        prev
          ? {
              ...prev,
              slot_interval_minutes:
                saved.slot_interval_minutes ?? saved.slotIntervalMinutes,
            }
          : prev
      );
    }
    return saved;
  };

  const handleAddBlackout = async (payload) => {
    const created = await createResourceBlackout(resourceId, payload);
    setBlackouts((prev) => {
      const next = [...prev, created];
      next.sort((a, b) => {
        const aTime = new Date(a.blackout_start || a.blackoutStart || 0).getTime();
        const bTime = new Date(b.blackout_start || b.blackoutStart || 0).getTime();
        return aTime - bTime;
      });
      return next;
    });
  };

  const handleDeleteBlackout = async (blackoutId) => {
    await deleteResourceBlackout(resourceId, blackoutId);
    setBlackouts((prev) => prev.filter((item) => item.id !== blackoutId));
  };

  if (loading) {
    return <LoadingSpinner label="Loading resource availability..." fullHeight />;
  }

  const providerTimezone = profile?.timezone || null;
  const isActive = Boolean(resource?.is_active ?? resource?.isActive);
  const initialSlotInterval =
    availability?.slot_interval_minutes ??
    availability?.slotIntervalMinutes ??
    resource?.slot_interval_minutes ??
    resource?.slotIntervalMinutes ??
    null;
  const initialHours = availability?.hours || [];

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={
          <div className="flex items-center gap-2">
            <Link
              to="/dashboard/resources"
              className="inline-flex items-center gap-1 font-medium text-gray-600 hover:text-gray-900"
            >
              <ArrowLeft size={13} /> Resources
            </Link>
            <span>/</span>
            <span className="truncate text-gray-800">
              {resource?.name || resourceId}
            </span>
            <span>/</span>
            <span>Availability</span>
          </div>
        }
        title={
          resource?.name
            ? `${resource.name} — Availability`
            : "Resource Availability"
        }
        description="Configure weekly operating hours, slot generation interval, and blackout periods."
        actions={
          <div className="flex items-center gap-2">
            {resource && (
              <StatusBadge variant={isActive ? "active" : "inactive"}>
                {isActive ? "Active" : "Inactive"}
              </StatusBadge>
            )}
            <StatusBadge variant={providerTimezone ? "neutral" : "unconfigured"}>
              {providerTimezone ? `TZ: ${providerTimezone}` : "Timezone unset"}
            </StatusBadge>
            <button
              type="button"
              onClick={loadAll}
              className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 shadow-sm transition hover:bg-gray-50"
            >
              <RefreshCw size={14} /> Refresh
            </button>
          </div>
        }
      />

      {loadError && (
        <ErrorAlert
          title="Some availability data could not be loaded"
          message={loadError}
          code={loadErrorCode}
          onRetry={loadAll}
        />
      )}

      {!providerTimezone && (
        <ErrorAlert
          variant="warning"
          title="Provider timezone is not configured"
          message="Go to Bookable Resources to configure your canonical IANA timezone before setting blackout dates or generating slots."
        />
      )}

      {resource && (
        <>
          <OperatingHoursEditor
            key={resourceId}
            initialSlotInterval={initialSlotInterval}
            initialHours={initialHours}
            providerTimezone={providerTimezone}
            onSave={handleSaveAvailability}
          />

          <BlackoutDatesSection
            blackouts={blackouts}
            providerTimezone={providerTimezone}
            onAdd={handleAddBlackout}
            onDelete={handleDeleteBlackout}
          />
        </>
      )}
    </div>
  );
}

export default ResourceAvailabilityPage;
