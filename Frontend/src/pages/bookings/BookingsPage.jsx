import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  ClipboardList,
  PlayCircle,
  RefreshCw,
  Store,
  XCircle,
  CalendarDays,
  Clock,
  X,
} from "lucide-react";

import { useAuth } from "../../context/AuthContext";
import {
  BOOKING_STATUS_META,
  getBookings,
  getPublicVendorDetail,
  updateBookingStatus,
} from "../../services/bookingApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import { formatBookingSlotRange } from "../../utils/timezone";
import PageHeader from "../../components/common/PageHeader";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";
import ConfirmDialog from "../../components/common/ConfirmDialog";

function formatInr(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(num);
}

function BookingsPage() {
  const { user } = useAuth();
  const [bookings, setBookings] = useState([]);
  const [totalBookings, setTotalBookings] = useState(0);
  const [pageOffset, setPageOffset] = useState(0);
  const pageSize = 20;
  const [providerTimezones, setProviderTimezones] = useState({});
  const [statusFilter, setStatusFilter] = useState("all");
  const [viewMode, setViewMode] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionSuccess, setActionSuccess] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionCode, setActionCode] = useState(null);
  const [updatingId, setUpdatingId] = useState(null);
  const [confirmTarget, setConfirmTarget] = useState(null);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelReasonError, setCancelReasonError] = useState("");
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);

  const roleKeys = useMemo(
    () =>
      new Set([
        ...(user?.role_key ? [user.role_key] : []),
        ...(Array.isArray(user?.roles) ? user.roles : []),
      ]),
    [user]
  );
  const isStaff = roleKeys.has("moderator") || roleKeys.has("super_admin");
  const isProvider = roleKeys.has("service_provider");
  const activeView = viewMode ?? (isProvider ? "provider" : "customer");

  const fetchBookings = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const page = await getBookings(statusFilter, {
        limit: pageSize,
        offset: pageOffset,
      });
      setBookings(Array.isArray(page?.items) ? page.items : []);
      setTotalBookings(Number(page?.total) || 0);
    } catch (error) {
      setBookings([]);
      setTotalBookings(0);
      setLoadError(extractApiError(error, "Could not load bookings."));
    } finally {
      setLoading(false);
    }
  }, [statusFilter, pageOffset]);

  useEffect(() => {
    let active = true;
    getBookings(statusFilter, { limit: pageSize, offset: pageOffset })
      .then((page) => {
        if (!active) return;
        setBookings(Array.isArray(page?.items) ? page.items : []);
        setTotalBookings(Number(page?.total) || 0);
        setLoadError("");
      })
      .catch((error) => {
        if (!active) return;
        setBookings([]);
        setTotalBookings(0);
        setLoadError(extractApiError(error, "Could not load bookings."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [statusFilter, pageOffset]);

  useEffect(() => {
    const missingProviderIds = [
      ...new Set(
        bookings
          .filter((b) => !b.provider_timezone && b.provider_id)
          .map((b) => b.provider_id)
          .filter((id) => !(id in providerTimezones))
      ),
    ];
    if (missingProviderIds.length === 0) return undefined;

    let active = true;
    Promise.allSettled(
      missingProviderIds.map((id) =>
        getPublicVendorDetail(id).then((vendor) => [id, vendor?.timezone || null])
      )
    ).then((results) => {
      if (!active) return;
      const updates = {};
      results.forEach((res, idx) => {
        const providerId = missingProviderIds[idx];
        updates[providerId] = res.status === "fulfilled" ? res.value[1] : null;
      });
      setProviderTimezones((prev) => ({ ...prev, ...updates }));
    });

    return () => {
      active = false;
    };
  }, [bookings, providerTimezones]);

  const visibleBookings = useMemo(() => {
    if (isStaff || !isProvider) return bookings;
    if (activeView === "customer") {
      return bookings.filter((b) => b.user_id === user?.id);
    }
    return bookings.filter((b) => b.user_id !== user?.id);
  }, [bookings, isStaff, isProvider, activeView, user?.id]);

  const executeStatusChange = async (booking, nextStatus, { reason = null } = {}) => {
    if (updatingId) return;
    setUpdatingId(booking.id);
    setActionSuccess("");
    setActionError("");
    setActionCode(null);

    try {
      const updated = await updateBookingStatus(booking.id, nextStatus, { reason });
      const meta = BOOKING_STATUS_META[updated.status] || {
        label: updated.status_label || updated.status.toUpperCase(),
      };
      setActionSuccess(
        `Booking "${updated.service_title || updated.id}" updated to ${meta.label}.`
      );
      setConfirmTarget(null);
      setCancelReason("");
      setCancelReasonError("");
      await fetchBookings();
    } catch (error) {
      setActionError(
        extractApiError(error, "Could not update booking status.")
      );
      setActionCode(extractErrorCode(error));
      setConfirmTarget(null);
      setCancelReason("");
      setCancelReasonError("");
    } finally {
      setUpdatingId(null);
    }
  };

  const renderActions = (booking) => {
    const isCustomerOwn = booking.user_id === user?.id;
    const canManageAsProvider = isStaff || (isProvider && !isCustomerOwn);
    const isBusy = updatingId === booking.id || Boolean(updatingId);

    if (booking.status === "completed" || booking.status === "cancelled") {
      return null;
    }

    const slotStartMs = booking.slot_start
      ? new Date(booking.slot_start).getTime()
      : null;
    const EARLY_START_MS = 15 * 60 * 1000;
    const canStartNow =
      slotStartMs === null ||
      !Number.isFinite(slotStartMs) ||
      nowMs >= slotStartMs - EARLY_START_MS;
    const customerCanCancelConfirmed =
      slotStartMs === null ||
      !Number.isFinite(slotStartMs) ||
      nowMs < slotStartMs;

    const buttons = [];
    const helperNotes = [];

    if (canManageAsProvider) {
      if (booking.status === "pending") {
        buttons.push(
          <button
            key="confirm"
            type="button"
            disabled={isBusy}
            onClick={() => executeStatusChange(booking, "confirmed")}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <CheckCircle2 size={13} /> Confirm
          </button>
        );
      }
      if (booking.status === "confirmed") {
        buttons.push(
          <button
            key="in_progress"
            type="button"
            disabled={isBusy || !canStartNow}
            onClick={() => executeStatusChange(booking, "in_progress")}
            title={
              canStartNow
                ? "Start this booking"
                : "Bookings can only be started up to 15 minutes before the scheduled slot start."
            }
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <PlayCircle size={13} /> Start / In Progress
          </button>
        );
        if (!canStartNow) {
          helperNotes.push(
            "Start opens 15 minutes before the scheduled slot start."
          );
        }
      }
      if (booking.status === "in_progress") {
        buttons.push(
          <button
            key="complete"
            type="button"
            disabled={isBusy}
            onClick={() => executeStatusChange(booking, "completed")}
            className="inline-flex items-center gap-1.5 rounded-xl bg-green-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-green-800 disabled:opacity-50"
          >
            <CheckCircle2 size={13} /> Complete
          </button>
        );
      }
    }

    const requiresReason =
      canManageAsProvider && booking.status === "in_progress";

    if (canManageAsProvider) {
      const cancelLabel =
        booking.status === "pending" ? "Reject / Cancel" : "Cancel";
      buttons.push(
        <button
          key="cancel"
          type="button"
          disabled={isBusy}
          onClick={() => {
            setCancelReason("");
            setCancelReasonError("");
            setConfirmTarget({
              booking,
              nextStatus: "cancelled",
              label: cancelLabel,
              requiresReason,
            });
          }}
          className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
        >
          <XCircle size={13} /> {cancelLabel}
        </button>
      );
    } else if (isCustomerOwn) {
      if (booking.status === "pending") {
        buttons.push(
          <button
            key="cancel"
            type="button"
            disabled={isBusy}
            onClick={() => {
              setCancelReason("");
              setCancelReasonError("");
              setConfirmTarget({
                booking,
                nextStatus: "cancelled",
                label: "Cancel",
                requiresReason: false,
              });
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
          >
            <XCircle size={13} /> Cancel
          </button>
        );
      } else if (booking.status === "confirmed") {
        if (customerCanCancelConfirmed) {
          buttons.push(
            <button
              key="cancel"
              type="button"
              disabled={isBusy}
              onClick={() => {
                setCancelReason("");
                setCancelReasonError("");
                setConfirmTarget({
                  booking,
                  nextStatus: "cancelled",
                  label: "Cancel",
                  requiresReason: false,
                });
              }}
              className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:opacity-50"
            >
              <XCircle size={13} /> Cancel
            </button>
          );
        } else {
          helperNotes.push(
            "Self-cancellation is unavailable once the scheduled slot has started."
          );
        }
      } else if (booking.status === "in_progress") {
        helperNotes.push(
          "In-progress bookings cannot be self-cancelled. Contact the provider or support."
        );
      }
    }

    if (buttons.length === 0 && helperNotes.length === 0) {
      return null;
    }

    return (
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-4">
        <div className="text-[11px] font-medium text-amber-800">
          {helperNotes.join(" ")}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {buttons}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Bookings"
        description={
          isStaff
            ? "Monitor and manage platform-wide booking requests and fulfillment status."
            : isProvider
              ? "Approve and fulfill incoming bookings or track your own requests."
              : "Track the live status of your event booking requests."
        }
        actions={
          <div className="flex items-center gap-2">
            {!isProvider && !isStaff && (
              <Link
                to="/catalog"
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Store size={14} /> Browse Vendors
              </Link>
            )}
            <button
              type="button"
              onClick={fetchBookings}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 shadow-sm hover:bg-gray-50 disabled:opacity-50"
            >
              <RefreshCw size={14} /> Refresh
            </button>
          </div>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-gray-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center gap-1 rounded-xl border border-gray-200 bg-gray-50 p-1">
          {[
            { key: "all", label: "All" },
            { key: "pending", label: "REQUESTED" },
            { key: "confirmed", label: "CONFIRMED" },
            { key: "in_progress", label: "IN_PROGRESS" },
            { key: "completed", label: "COMPLETED" },
            { key: "cancelled", label: "CANCELLED" },
          ].map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setStatusFilter(tab.key);
                setPageOffset(0);
              }}
              className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                statusFilter === tab.key
                  ? "bg-gray-900 text-white"
                  : "text-gray-600 hover:bg-white"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {isProvider && !isStaff && (
          <div className="flex items-center gap-1 rounded-xl border border-gray-200 bg-gray-50 p-1">
            <button
              type="button"
              onClick={() => setViewMode("provider")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeView === "provider"
                  ? "bg-rose-600 text-white"
                  : "text-gray-600 hover:bg-white"
              }`}
            >
              Provider Queue
            </button>
            <button
              type="button"
              onClick={() => setViewMode("customer")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeView === "customer"
                  ? "bg-rose-600 text-white"
                  : "text-gray-600 hover:bg-white"
              }`}
            >
              My Requests
            </button>
          </div>
        )}
      </div>

      {actionSuccess && <ErrorAlert variant="success" message={actionSuccess} />}
      {actionError && <ErrorAlert message={actionError} code={actionCode} />}
      {loadError && (
        <ErrorAlert
          title="Could not load bookings"
          message={loadError}
          onRetry={fetchBookings}
        />
      )}

      {loading ? (
        <LoadingSpinner label="Loading bookings..." fullHeight />
      ) : visibleBookings.length === 0 ? (
        <EmptyState
          icon={ClipboardList}
          title="No bookings found"
          description={
            statusFilter !== "all"
              ? "No bookings match the selected status."
              : activeView === "provider" && isProvider
                ? "Incoming customer booking requests will appear in this queue."
                : "Browse verified vendors and select an available time slot to create your first booking."
          }
          action={
            !isProvider && !isStaff ? (
              <Link
                to="/catalog"
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Store size={14} /> Explore Vendors
              </Link>
            ) : null
          }
        />
      ) : (
        <div className="space-y-4">
          {visibleBookings.map((booking) => {
            const meta = BOOKING_STATUS_META[booking.status] || {
              label: booking.status_label || booking.status.toUpperCase(),
              variant: "neutral",
            };

            return (
              <article
                key={booking.id}
                className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-semibold text-gray-900">
                        {booking.service_title || "Deleted Service"}
                      </h3>
                      <StatusBadge variant={meta.variant}>
                        {booking.status_label || meta.label}
                      </StatusBadge>
                    </div>
                    <p className="mt-1 text-xs text-gray-500">
                      Provider:{" "}
                      <span className="font-medium text-gray-800">
                        {booking.provider_name || "—"}
                      </span>
                      {(isStaff || (isProvider && booking.user_id !== user?.id)) && (
                        <>
                          {" "}
                          • Customer:{" "}
                          <span className="font-medium text-gray-800">
                            {booking.customer_name || "—"}
                          </span>
                        </>
                      )}
                    </p>
                  </div>

                  <p className="text-base font-bold text-gray-900">
                    {formatInr(booking.amount)}
                  </p>
                </div>

                <dl className="mt-4 grid grid-cols-1 gap-3 rounded-xl bg-gray-50 p-3.5 text-xs sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <dt className="inline-flex items-center gap-1 text-gray-500">
                      <CalendarDays size={12} /> Booking Date
                    </dt>
                    <dd className="mt-0.5 font-semibold text-gray-900">
                      {booking.booking_date}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-gray-500">Resource</dt>
                    <dd className="mt-0.5 font-semibold text-gray-900">
                      {booking.resource_name || "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="inline-flex items-center gap-1 text-gray-500">
                      <Clock size={12} /> Time Slot
                    </dt>
                    <dd className="mt-0.5 font-semibold text-gray-900">
                      {booking.slot_start && booking.slot_end
                        ? formatBookingSlotRange(
                            booking.slot_start,
                            booking.slot_end,
                            booking.provider_timezone ||
                              providerTimezones[booking.provider_id] ||
                              null
                          )
                        : "Date-only legacy booking"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-gray-500">Linked Event</dt>
                    <dd className="mt-0.5 font-semibold text-gray-900">
                      {booking.event_title || "None"}
                    </dd>
                  </div>
                </dl>

                {booking.notes && (
                  <p className="mt-3 text-xs text-gray-600">
                    <span className="font-semibold text-gray-800">Notes:</span>{" "}
                    {booking.notes}
                  </p>
                )}

                {renderActions(booking)}
              </article>
            );
          })}
        </div>
      )}

      {!loading && totalBookings > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gray-200 bg-white px-4 py-3 text-xs text-gray-600">
          <span>
            Showing {Math.min(pageOffset + 1, totalBookings)}–
            {Math.min(pageOffset + bookings.length, totalBookings)} of{" "}
            {totalBookings} booking{totalBookings === 1 ? "" : "s"}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={pageOffset === 0}
              onClick={() => setPageOffset((prev) => Math.max(prev - pageSize, 0))}
              className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 font-semibold text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={pageOffset + pageSize >= totalBookings}
              onClick={() => setPageOffset((prev) => prev + pageSize)}
              className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 font-semibold text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}

      {confirmTarget && !confirmTarget.requiresReason && (
        <ConfirmDialog
          isOpen
          title={`${confirmTarget.label || "Cancel"} this booking?`}
          message="Cancelling frees the reserved time slot immediately for other customers. This action cannot be undone."
          confirmLabel={confirmTarget.label || "Cancel Booking"}
          variant="danger"
          loading={Boolean(updatingId)}
          onConfirm={() =>
            executeStatusChange(confirmTarget.booking, confirmTarget.nextStatus)
          }
          onCancel={() => setConfirmTarget(null)}
        />
      )}

      {confirmTarget && confirmTarget.requiresReason && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cancel-reason-title"
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const trimmed = cancelReason.trim();
              if (!trimmed) {
                setCancelReasonError(
                  "A non-empty cancellation reason is required for in-progress bookings."
                );
                return;
              }
              executeStatusChange(confirmTarget.booking, "cancelled", {
                reason: trimmed,
              });
            }}
            className="w-full max-w-md rounded-2xl border border-gray-200 bg-white p-6 shadow-xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="cancel-reason-title"
                  className="text-base font-semibold text-gray-900"
                >
                  Cancel in-progress booking?
                </h3>
                <p className="mt-1 text-xs text-gray-500">
                  A cancellation reason is required when cancelling an active
                  in-progress booking. The slot will be released immediately.
                </p>
              </div>
              <button
                type="button"
                disabled={Boolean(updatingId)}
                onClick={() => setConfirmTarget(null)}
                aria-label="Close modal"
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
              >
                <X size={18} />
              </button>
            </div>

            <div className="mt-4">
              <label
                htmlFor="in-progress-cancel-reason"
                className="mb-1.5 block text-xs font-medium text-gray-700"
              >
                Cancellation Reason *
              </label>
              <textarea
                id="in-progress-cancel-reason"
                rows={3}
                maxLength={500}
                value={cancelReason}
                onChange={(e) => {
                  setCancelReason(e.target.value);
                  setCancelReasonError("");
                }}
                placeholder="Explain why this in-progress booking is being cancelled..."
                className="w-full resize-none rounded-xl border border-gray-200 px-3 py-2 text-sm text-gray-800 outline-none focus:border-red-400 focus:ring-2 focus:ring-red-100"
              />
              {cancelReasonError && (
                <p className="mt-1 text-xs text-red-600">{cancelReasonError}</p>
              )}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={Boolean(updatingId)}
                onClick={() => setConfirmTarget(null)}
                className="rounded-xl border border-gray-200 bg-white px-4 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50"
              >
                Back
              </button>
              <button
                type="submit"
                disabled={Boolean(updatingId)}
                className="rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-60"
              >
                {updatingId ? "Cancelling..." : "Confirm Cancellation"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default BookingsPage;
