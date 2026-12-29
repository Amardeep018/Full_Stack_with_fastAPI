import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Calendar,
  CheckCircle2,
  Clock,
  Globe,
  Layers,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Store,
} from "lucide-react";

import { useAuth } from "../../context/AuthContext";
import {
  createBooking,
  createIdempotencyKey,
  getAvailableServiceSlots,
  getMyEvents,
  getPublicVendorDetail,
  getPublicVendorServices,
} from "../../services/bookingApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import { formatBookingSlotRange } from "../../utils/timezone";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";

function formatInr(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(num);
}

function getTomorrowIso() {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatSlotTimeOnly(localIso, timeZone) {
  try {
    return new Intl.DateTimeFormat("en-IN", {
      timeZone,
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }).format(new Date(localIso));
  } catch {
    return localIso;
  }
}

function VendorDetailPage() {
  const { providerId } = useParams();
  const location = useLocation();
  const { isAuthenticated } = useAuth();

  const [vendor, setVendor] = useState(null);
  const [services, setServices] = useState([]);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [selectedServiceId, setSelectedServiceId] = useState("");
  const [selectedDate, setSelectedDate] = useState(getTomorrowIso);
  const [slotsData, setSlotsData] = useState(null);
  const [slotsLoading, setSlotsLoading] = useState(false);
  const [slotsError, setSlotsError] = useState("");
  const [slotsCode, setSlotsCode] = useState(null);

  const [selectedResourceId, setSelectedResourceId] = useState("");
  const [selectedSlot, setSelectedSlot] = useState(null);
  const [selectedEventId, setSelectedEventId] = useState("");
  const [notes, setNotes] = useState("");

  // Tracks the active Idempotency-Key for the current logical checkout payload
  const idemRef = useRef({ key: null, fingerprint: null });
  const [submitting, setSubmitting] = useState(false);
  const [canRetrySameKey, setCanRetrySameKey] = useState(false);
  const [bookingError, setBookingError] = useState("");
  const [bookingCode, setBookingCode] = useState(null);
  const [confirmedBooking, setConfirmedBooking] = useState(null);
  const [wasReplay, setWasReplay] = useState(false);

  const loadVendor = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    const [vendorRes, servicesRes] = await Promise.allSettled([
      getPublicVendorDetail(providerId),
      getPublicVendorServices(providerId),
    ]);

    if (vendorRes.status === "fulfilled") {
      setVendor(vendorRes.value);
    } else {
      setVendor(null);
      setLoadError(
        extractApiError(vendorRes.reason, "Could not load vendor profile.")
      );
    }

    if (servicesRes.status === "fulfilled") {
      const list = Array.isArray(servicesRes.value) ? servicesRes.value : [];
      setServices(list);
      setSelectedServiceId((prev) =>
        prev && list.some((s) => s.id === prev) ? prev : list[0]?.id || ""
      );
    } else {
      setServices([]);
      if (vendorRes.status === "fulfilled") {
        setLoadError(
          extractApiError(servicesRes.reason, "Could not load vendor services.")
        );
      }
    }
    setLoading(false);
  }, [providerId]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([
      getPublicVendorDetail(providerId),
      getPublicVendorServices(providerId),
    ]).then(([vendorRes, servicesRes]) => {
      if (!active) return;
      if (vendorRes.status === "fulfilled") {
        setVendor(vendorRes.value);
        setLoadError("");
      } else {
        setVendor(null);
        setLoadError(
          extractApiError(vendorRes.reason, "Could not load vendor profile.")
        );
      }

      if (servicesRes.status === "fulfilled") {
        const list = Array.isArray(servicesRes.value) ? servicesRes.value : [];
        setServices(list);
        setSelectedServiceId((prev) =>
          prev && list.some((s) => s.id === prev) ? prev : list[0]?.id || ""
        );
      } else {
        setServices([]);
        if (vendorRes.status === "fulfilled") {
          setLoadError(
            extractApiError(servicesRes.reason, "Could not load vendor services.")
          );
        }
      }
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [providerId]);

  useEffect(() => {
    if (!isAuthenticated) return undefined;
    let active = true;
    getMyEvents()
      .then((data) => {
        if (!active) return;
        const eligible = (Array.isArray(data) ? data : []).filter(
          (ev) => ev.status !== "cancelled" && ev.status !== "completed"
        );
        setEvents(eligible);
      })
      .catch(() => {
        if (active) setEvents([]);
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated]);

  const fetchSlots = useCallback(async () => {
    if (!providerId || !selectedServiceId || !selectedDate) {
      setSlotsData(null);
      return;
    }
    setSlotsLoading(true);
    setSlotsError("");
    setSlotsCode(null);
    setSelectedSlot(null);
    setCanRetrySameKey(false);
    idemRef.current = { key: null, fingerprint: null };

    try {
      const data = await getAvailableServiceSlots(
        providerId,
        selectedServiceId,
        selectedDate
      );
      setSlotsData(data);
      const resources = Array.isArray(data?.resources) ? data.resources : [];
      setSelectedResourceId((prev) => {
        if (prev && resources.some((r) => r.resource_id === prev)) return prev;
        const firstConfigured = resources.find((r) => r.configured);
        return (firstConfigured || resources[0])?.resource_id || "";
      });
    } catch (error) {
      setSlotsData(null);
      setSelectedResourceId("");
      setSlotsError(
        extractApiError(
          error,
          "Could not load available slots for this service and date."
        )
      );
      setSlotsCode(extractErrorCode(error));
    } finally {
      setSlotsLoading(false);
    }
  }, [providerId, selectedServiceId, selectedDate]);

  useEffect(() => {
    if (!providerId || !selectedServiceId || !selectedDate) return undefined;
    let active = true;
    idemRef.current = { key: null, fingerprint: null };

    getAvailableServiceSlots(providerId, selectedServiceId, selectedDate)
      .then((data) => {
        if (!active) return;
        setSlotsData(data);
        setSlotsError("");
        setSlotsCode(null);
        setSelectedSlot(null);
        setCanRetrySameKey(false);
        const resources = Array.isArray(data?.resources) ? data.resources : [];
        setSelectedResourceId((prev) => {
          if (prev && resources.some((r) => r.resource_id === prev)) return prev;
          const firstConfigured = resources.find((r) => r.configured);
          return (firstConfigured || resources[0])?.resource_id || "";
        });
      })
      .catch((error) => {
        if (!active) return;
        setSlotsData(null);
        setSelectedResourceId("");
        setSlotsError(
          extractApiError(
            error,
            "Could not load available slots for this service and date."
          )
        );
        setSlotsCode(extractErrorCode(error));
      })
      .finally(() => {
        if (active) setSlotsLoading(false);
      });

    return () => {
      active = false;
    };
  }, [providerId, selectedServiceId, selectedDate]);

  const selectedService = useMemo(
    () => services.find((s) => s.id === selectedServiceId) || null,
    [services, selectedServiceId]
  );

  const activeResource = useMemo(() => {
    const resources = slotsData?.resources || [];
    return (
      resources.find((r) => r.resource_id === selectedResourceId) || null
    );
  }, [slotsData, selectedResourceId]);

  const resetIdempotency = () => {
    idemRef.current = { key: null, fingerprint: null };
    setCanRetrySameKey(false);
  };

  const handleSubmitBooking = async (event, isRetry = false) => {
    if (event) event.preventDefault();
    if (!selectedService || !activeResource || !selectedSlot || submitting) return;

    setSubmitting(true);
    setBookingError("");
    setBookingCode(null);

    const payload = {
      providerId,
      serviceId: selectedService.id,
      resourceId: activeResource.resource_id,
      slotStart: selectedSlot.slot_start,
      slotEnd: selectedSlot.slot_end,
      ...(selectedEventId ? { eventId: selectedEventId } : {}),
      ...(notes.trim() ? { notes: notes.trim() } : {}),
    };
    const fingerprint = JSON.stringify(payload);

    let key = idemRef.current.key;
    if (!isRetry || !key || idemRef.current.fingerprint !== fingerprint) {
      if (!key || idemRef.current.fingerprint !== fingerprint) {
        key = createIdempotencyKey();
        idemRef.current = { key, fingerprint };
      }
    }

    try {
      const { data, isReplay } = await createBooking(payload, key);
      setConfirmedBooking(data);
      setWasReplay(isReplay);
      setCanRetrySameKey(false);
      // Clear key after confirmed creation so any future booking gets a fresh UUID
      idemRef.current = { key: null, fingerprint: null };
    } catch (error) {
      const status = error?.response?.status;
      const errCode = extractErrorCode(error);
      setBookingError(
        extractApiError(error, "Could not complete booking request.")
      );
      setBookingCode(errCode);

      if (!error?.response || (status >= 500 && status < 600)) {
        // Uncertain network/server outcome: keep exact key + payload for safe retry
        setCanRetrySameKey(true);
      } else if (errCode === "slot_unavailable") {
        setCanRetrySameKey(false);
        idemRef.current = { key: null, fingerprint: null };
        setSelectedSlot(null);
        fetchSlots();
      } else if (errCode === "idempotency_key_conflict") {
        setCanRetrySameKey(false);
      } else {
        setCanRetrySameKey(false);
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-gray-50 p-6">
        <LoadingSpinner label="Loading vendor details..." fullHeight />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="border-b border-gray-200 bg-white">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link
            to="/catalog"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-gray-700 hover:text-gray-900"
          >
            <ArrowLeft size={15} /> Back to Vendors
          </Link>
          <div className="flex items-center gap-2">
            {isAuthenticated ? (
              <Link
                to="/dashboard/bookings"
                className="rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50"
              >
                My Bookings
              </Link>
            ) : (
              <Link
                to="/login"
                state={{ from: location }}
                className="rounded-xl bg-gray-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-gray-800"
              >
                Log In
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {loadError && !vendor ? (
          <ErrorAlert
            title="Vendor unavailable"
            message={loadError}
            onRetry={loadVendor}
          />
        ) : vendor ? (
          <>
            <section className="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-2xl font-bold text-gray-900">
                      {vendor.business_name}
                    </h1>
                    <StatusBadge variant="default">
                      {vendor.service_category}
                    </StatusBadge>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-gray-500">
                    <span className="inline-flex items-center gap-1">
                      <MapPin size={13} /> {vendor.business_location}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Globe size={13} />{" "}
                      {vendor.timezone || "Timezone not configured"}
                    </span>
                  </div>
                  <p className="mt-3 max-w-3xl text-sm leading-6 text-gray-600">
                    {vendor.business_description}
                  </p>
                </div>
              </div>
            </section>

            {confirmedBooking ? (
              <section className="rounded-2xl border border-green-200 bg-white p-6 shadow-sm">
                <div className="flex items-start gap-3">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-green-50 text-green-600">
                    <CheckCircle2 size={24} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-lg font-bold text-gray-900">
                        Booking Request Confirmed by Server
                      </h2>
                      <StatusBadge variant="unbookable">
                        {confirmedBooking.status_label ||
                          confirmedBooking.status.toUpperCase()}
                      </StatusBadge>
                      {wasReplay && (
                        <StatusBadge variant="default">
                          Idempotent Replay
                        </StatusBadge>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-gray-600">
                      Reference ID:{" "}
                      <span className="font-mono font-semibold text-gray-900">
                        {confirmedBooking.id}
                      </span>
                    </p>

                    <dl className="mt-4 grid grid-cols-1 gap-3 rounded-xl bg-gray-50 p-4 text-xs sm:grid-cols-2 lg:grid-cols-3">
                      <div>
                        <dt className="text-gray-500">Service</dt>
                        <dd className="font-semibold text-gray-900">
                          {confirmedBooking.service_title}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-gray-500">Resource</dt>
                        <dd className="font-semibold text-gray-900">
                          {confirmedBooking.resource_name}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-gray-500">Server-Verified Price</dt>
                        <dd className="font-semibold text-gray-900">
                          {formatInr(confirmedBooking.amount)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-gray-500">Booking Date</dt>
                        <dd className="font-semibold text-gray-900">
                          {confirmedBooking.booking_date}
                        </dd>
                      </div>
                      <div className="sm:col-span-2">
                        <dt className="text-gray-500">Time Slot</dt>
                        <dd className="font-semibold text-gray-900">
                          {formatBookingSlotRange(
                            confirmedBooking.slot_start,
                            confirmedBooking.slot_end,
                            vendor.timezone
                          )}
                        </dd>
                      </div>
                    </dl>

                    <div className="mt-5 flex flex-wrap gap-2">
                      <Link
                        to="/dashboard/bookings"
                        className="rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white hover:bg-gray-800"
                      >
                        Track My Bookings
                      </Link>
                      <button
                        type="button"
                        onClick={() => {
                          setConfirmedBooking(null);
                          setWasReplay(false);
                          setSelectedSlot(null);
                          setNotes("");
                          resetIdempotency();
                          fetchSlots();
                        }}
                        className="rounded-xl border border-gray-200 bg-white px-4 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50"
                      >
                        Book Another Slot
                      </button>
                    </div>
                  </div>
                </div>
              </section>
            ) : services.length === 0 ? (
              <EmptyState
                icon={Store}
                title="No bookable services available yet"
                description="This provider has not published any active, fully configured services with duration and assigned resources."
              />
            ) : (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.2fr_1fr]">
                {/* Left: Service + Date + Resource + Slot Selector */}
                <div className="space-y-5">
                  <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
                    <h2 className="text-base font-semibold text-gray-900">
                      1. Choose Service &amp; Date
                    </h2>
                    <div className="mt-4 space-y-2.5">
                      {services.map((svc) => {
                        const isSelected = svc.id === selectedServiceId;
                        return (
                          <button
                            key={svc.id}
                            type="button"
                            onClick={() => {
                              setSelectedServiceId(svc.id);
                              setSelectedSlot(null);
                              resetIdempotency();
                            }}
                            className={`w-full rounded-xl border p-4 text-left transition ${
                              isSelected
                                ? "border-rose-400 bg-rose-50/60 ring-2 ring-rose-100"
                                : "border-gray-200 bg-white hover:bg-gray-50"
                            }`}
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div>
                                <p className="text-sm font-semibold text-gray-900">
                                  {svc.title}
                                </p>
                                <p className="mt-0.5 text-xs text-gray-500">
                                  {svc.category} • {svc.duration_minutes} min
                                </p>
                              </div>
                              <p className="text-sm font-bold text-gray-900">
                                {formatInr(svc.price)}
                              </p>
                            </div>
                            {svc.description && (
                              <p className="mt-2 text-xs leading-5 text-gray-600">
                                {svc.description}
                              </p>
                            )}
                          </button>
                        );
                      })}
                    </div>

                    <div className="mt-5 flex flex-wrap items-end gap-3">
                      <div>
                        <label
                          htmlFor="slot-date"
                          className="mb-1.5 block text-xs font-medium text-gray-700"
                        >
                          Preferred Date ({vendor.timezone || "Provider TZ"})
                        </label>
                        <div className="relative">
                          <Calendar
                            size={15}
                            className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
                          />
                          <input
                            id="slot-date"
                            type="date"
                            value={selectedDate}
                            onChange={(e) => {
                              setSelectedDate(e.target.value);
                              setSelectedSlot(null);
                              resetIdempotency();
                            }}
                            className="rounded-xl border border-gray-200 bg-white py-2 pl-9 pr-3 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
                          />
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={fetchSlots}
                        disabled={slotsLoading}
                        className="inline-flex h-[38px] items-center gap-1.5 rounded-xl border border-gray-200 bg-white px-3.5 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                      >
                        <RefreshCw size={13} /> Refresh Slots
                      </button>
                    </div>
                  </section>

                  <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="text-base font-semibold text-gray-900">
                        2. Select Resource &amp; Available Slot
                      </h2>
                      {slotsData && (
                        <StatusBadge variant="neutral">
                          {slotsData.timezone} • {slotsData.duration_minutes}{" "}
                          min
                        </StatusBadge>
                      )}
                    </div>

                    {slotsLoading ? (
                      <LoadingSpinner label="Checking real-time availability..." />
                    ) : slotsError ? (
                      <div className="mt-4">
                        <ErrorAlert
                          title="Availability unavailable"
                          message={slotsError}
                          code={slotsCode}
                          onRetry={fetchSlots}
                        />
                      </div>
                    ) : slotsData ? (
                      <div className="mt-4 space-y-4">
                        <div className="flex flex-wrap gap-2">
                          {slotsData.resources.map((res) => {
                            const active =
                              res.resource_id === selectedResourceId;
                            return (
                              <button
                                key={res.resource_id}
                                type="button"
                                onClick={() => {
                                  setSelectedResourceId(res.resource_id);
                                  setSelectedSlot(null);
                                  resetIdempotency();
                                }}
                                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold transition ${
                                  active
                                    ? "border-gray-900 bg-gray-900 text-white"
                                    : "border-gray-200 bg-white text-gray-700 hover:bg-gray-50"
                                }`}
                              >
                                <Layers size={13} />
                                {res.resource_name}
                                {!res.configured && (
                                  <span className="text-[10px] opacity-80">
                                    (unconfigured)
                                  </span>
                                )}
                              </button>
                            );
                          })}
                        </div>

                        {activeResource && !activeResource.configured ? (
                          <ErrorAlert
                            variant="warning"
                            title="Resource not configured for slot generation"
                            message="This resource does not have a slot generation interval configured yet."
                            code={activeResource.error_code}
                          />
                        ) : activeResource ? (
                          <>
                            <p className="text-xs text-gray-500">
                              Slot interval:{" "}
                              <span className="font-semibold text-gray-800">
                                {activeResource.slot_interval_minutes} min
                              </span>{" "}
                              • Times shown in{" "}
                              <span className="font-semibold text-gray-800">
                                {slotsData.timezone}
                              </span>
                            </p>

                            {activeResource.slots.length === 0 ? (
                              <p className="rounded-xl border border-dashed border-gray-200 py-8 text-center text-xs text-gray-500">
                                No available slots on {selectedDate} for this
                                resource. Try another date or resource.
                              </p>
                            ) : (
                              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                                {activeResource.slots.map((slot) => {
                                  const picked =
                                    selectedSlot?.slot_start ===
                                    slot.slot_start;
                                  return (
                                    <button
                                      key={slot.slot_start}
                                      type="button"
                                      onClick={() => {
                                        setSelectedSlot(slot);
                                        setBookingError("");
                                        setBookingCode(null);
                                        resetIdempotency();
                                      }}
                                      className={`rounded-xl border px-3 py-2.5 text-center text-xs font-semibold transition ${
                                        picked
                                          ? "border-rose-600 bg-rose-600 text-white"
                                          : "border-gray-200 bg-white text-gray-800 hover:border-rose-300 hover:bg-rose-50"
                                      }`}
                                    >
                                      {formatSlotTimeOnly(
                                        slot.local_start,
                                        slotsData.timezone
                                      )}{" "}
                                      –{" "}
                                      {formatSlotTimeOnly(
                                        slot.local_end,
                                        slotsData.timezone
                                      )}
                                    </button>
                                  );
                                })}
                              </div>
                            )}
                          </>
                        ) : null}
                      </div>
                    ) : null}
                  </section>
                </div>

                {/* Right: Idempotent Checkout Summary */}
                <aside className="h-fit rounded-2xl border border-gray-200 bg-white p-5 shadow-sm lg:sticky lg:top-6">
                  <h2 className="text-base font-semibold text-gray-900">
                    3. Booking Checkout
                  </h2>
                  <p className="mt-1 flex items-center gap-1.5 text-[11px] text-gray-500">
                    <ShieldCheck size={13} className="text-green-600" />
                    Authoritative price is enforced by the server. Protected by
                    Idempotency-Key.
                  </p>

                  <dl className="mt-4 space-y-2 rounded-xl bg-gray-50 p-3.5 text-xs">
                    <div className="flex justify-between gap-2">
                      <dt className="text-gray-500">Service</dt>
                      <dd className="text-right font-semibold text-gray-900">
                        {selectedService?.title || "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-gray-500">Resource</dt>
                      <dd className="text-right font-semibold text-gray-900">
                        {activeResource?.resource_name || "—"}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2">
                      <dt className="text-gray-500">Slot</dt>
                      <dd className="text-right font-semibold text-gray-900">
                        {selectedSlot && slotsData ? (
                          <>
                            {selectedDate},{" "}
                            {formatSlotTimeOnly(
                              selectedSlot.local_start,
                              slotsData.timezone
                            )}{" "}
                            –{" "}
                            {formatSlotTimeOnly(
                              selectedSlot.local_end,
                              slotsData.timezone
                            )}
                          </>
                        ) : (
                          "Select a slot"
                        )}
                      </dd>
                    </div>
                    <div className="flex justify-between gap-2 border-t border-gray-200 pt-2">
                      <dt className="font-semibold text-gray-700">
                        Listed Price
                      </dt>
                      <dd className="text-sm font-bold text-gray-900">
                        {slotsData
                          ? formatInr(slotsData.price)
                          : selectedService
                            ? formatInr(selectedService.price)
                            : "—"}
                      </dd>
                    </div>
                  </dl>

                  {bookingError && (
                    <div className="mt-4 space-y-2">
                      <ErrorAlert
                        message={bookingError}
                        code={bookingCode}
                      />
                      {canRetrySameKey && (
                        <button
                          type="button"
                          disabled={submitting}
                          onClick={() => handleSubmitBooking(null, true)}
                          className="w-full rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                        >
                          Retry Same Request (Same Idempotency-Key)
                        </button>
                      )}
                      {bookingCode === "idempotency_key_conflict" && (
                        <button
                          type="button"
                          onClick={() => {
                            resetIdempotency();
                            setBookingError("");
                            setBookingCode(null);
                          }}
                          className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50"
                        >
                          Start Fresh Request Key
                        </button>
                      )}
                    </div>
                  )}

                  {!isAuthenticated ? (
                    <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
                      <p className="font-semibold">Sign in required to book</p>
                      <p className="mt-1">
                        Log in with your customer account to reserve this time
                        slot securely.
                      </p>
                      <Link
                        to="/login"
                        state={{ from: location }}
                        className="mt-3 inline-flex w-full items-center justify-center rounded-xl bg-gray-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-gray-800"
                      >
                        Log In to Book
                      </Link>
                    </div>
                  ) : (
                    <form
                      onSubmit={(e) => handleSubmitBooking(e, false)}
                      className="mt-5 space-y-4"
                    >
                      {events.length > 0 && (
                        <div>
                          <label
                            htmlFor="checkout-event"
                            className="mb-1.5 block text-xs font-medium text-gray-700"
                          >
                            Link to Event (optional)
                          </label>
                          <select
                            id="checkout-event"
                            value={selectedEventId}
                            onChange={(e) => {
                              setSelectedEventId(e.target.value);
                              resetIdempotency();
                            }}
                            className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs text-gray-800 outline-none focus:border-rose-400"
                          >
                            <option value="">No linked event</option>
                            {events.map((ev) => (
                              <option key={ev.id} value={ev.id}>
                                {ev.title}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      <div>
                        <label
                          htmlFor="checkout-notes"
                          className="mb-1.5 block text-xs font-medium text-gray-700"
                        >
                          Notes for Provider (optional)
                        </label>
                        <textarea
                          id="checkout-notes"
                          rows={3}
                          maxLength={1000}
                          value={notes}
                          onChange={(e) => {
                            setNotes(e.target.value);
                            resetIdempotency();
                          }}
                          placeholder="Any special requirements, setup preferences..."
                          className="w-full resize-none rounded-xl border border-gray-200 px-3 py-2 text-xs text-gray-800 outline-none focus:border-rose-400"
                        />
                      </div>

                      <button
                        type="submit"
                        disabled={!selectedSlot || submitting}
                        className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-rose-700 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Clock size={15} />
                        {submitting
                          ? "Submitting Booking..."
                          : "Confirm Booking Request"}
                      </button>
                    </form>
                  )}
                </aside>
              </div>
            )}
          </>
        ) : null}
      </main>
    </div>
  );
}

export default VendorDetailPage;
