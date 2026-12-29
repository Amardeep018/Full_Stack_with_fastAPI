import { Link } from "react-router-dom";
import StatusBadge from "../common/StatusBadge";

function ServiceResourcesSelector({
  resources = [],
  selectedIds = [],
  onChange,
  disabled = false,
}) {
  const resourcesById = new Map(resources.map((res) => [res.id, res]));
  const activeResources = resources.filter(
    (res) => Boolean(res.is_active ?? res.isActive)
  );
  // Only show inactive/unknown resources if already assigned (prevents new assignment)
  const assignedInactiveOrUnknown = selectedIds
    .map((id) => ({ id, resource: resourcesById.get(id) || null }))
    .filter(
      ({ resource }) =>
        !resource || !(resource.is_active ?? resource.isActive)
    );

  const hasActiveSelected = selectedIds.some((id) => {
    const res = resourcesById.get(id);
    return Boolean(res && (res.is_active ?? res.isActive));
  });

  const toggleResource = (resourceId) => {
    if (disabled) return;
    const exists = selectedIds.includes(resourceId);
    if (exists) {
      onChange(selectedIds.filter((id) => id !== resourceId));
    } else {
      const target = resourcesById.get(resourceId);
      // Never allow assigning an inactive or unknown resource
      if (!target || !(target.is_active ?? target.isActive)) {
        return;
      }
      onChange([...selectedIds, resourceId]);
    }
  };

  return (
    <div className="space-y-3">
      {activeResources.length === 0 ? (
        <div className="rounded-xl border border-dashed border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-900">
          <p className="font-semibold">No active resources available</p>
          <p className="mt-1">
            This service cannot accept bookings until at least one active
            resource is assigned.{" "}
            <Link to="/dashboard/resources" className="font-semibold underline">
              Manage Resources →
            </Link>
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {activeResources.map((resource) => {
            const checked = selectedIds.includes(resource.id);
            const isDefault = Boolean(
              resource.is_default ?? resource.isDefault
            );
            const interval =
              resource.slot_interval_minutes ?? resource.slotIntervalMinutes;

            return (
              <label
                key={resource.id}
                className={`flex cursor-pointer items-start justify-between gap-3 rounded-xl border p-3 transition ${
                  checked
                    ? "border-rose-300 bg-rose-50/60"
                    : "border-gray-200 bg-white hover:bg-gray-50"
                } ${disabled ? "cursor-not-allowed opacity-60" : ""}`}
              >
                <div className="flex items-start gap-2.5">
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={disabled}
                    onChange={() => toggleResource(resource.id)}
                    className="mt-0.5 h-4 w-4 accent-rose-600"
                  />
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-gray-900">
                        {resource.name}
                      </span>
                      {isDefault && (
                        <StatusBadge variant="default">Default</StatusBadge>
                      )}
                    </div>
                    <p className="mt-0.5 text-[11px] text-gray-500">
                      Type:{" "}
                      {resource.resource_type || resource.resourceType || "—"} •{" "}
                      {interval
                        ? `Interval: ${interval} min`
                        : "Interval not configured"}
                    </p>
                  </div>
                </div>
              </label>
            );
          })}
        </div>
      )}

      {assignedInactiveOrUnknown.length > 0 && (
        <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3">
          <p className="text-xs font-semibold text-amber-900">
            Previously Assigned Inactive Resources (uncheck to unassign)
          </p>
          {assignedInactiveOrUnknown.map(({ id, resource }) => (
            <label
              key={id}
              className={`flex cursor-pointer items-start justify-between gap-3 rounded-lg border border-amber-200 bg-white p-2.5 ${
                disabled ? "cursor-not-allowed opacity-60" : ""
              }`}
            >
              <div className="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  checked
                  disabled={disabled}
                  onChange={() => toggleResource(id)}
                  className="mt-0.5 h-4 w-4 accent-amber-700"
                />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-gray-800">
                      {resource ? resource.name : `Unknown resource (${id})`}
                    </span>
                    <StatusBadge variant="inactive">Inactive</StatusBadge>
                  </div>
                  <p className="mt-0.5 text-[11px] text-amber-800">
                    Inactive resources cannot be newly assigned or accept
                    bookings. Uncheck to remove this assignment before saving.
                  </p>
                </div>
              </div>
            </label>
          ))}
        </div>
      )}

      {!hasActiveSelected && (
        <p className="text-[11px] font-medium text-amber-700">
          Warning: Without at least one active assigned resource, this service
          will be marked Not Bookable.
        </p>
      )}
    </div>
  );
}

export default ServiceResourcesSelector;
