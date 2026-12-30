import api from "./api";

export const BOOKING_STATUS_META = {
  pending: { label: "REQUESTED", variant: "unbookable" },
  confirmed: { label: "CONFIRMED", variant: "default" },
  in_progress: { label: "IN_PROGRESS", variant: "bookable" },
  completed: { label: "COMPLETED", variant: "active" },
  cancelled: { label: "CANCELLED", variant: "inactive" },
};

export function createIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (ch) => {
    const r = (Math.random() * 16) | 0;
    const v = ch === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export async function getPublicVendors(params = {}) {
  const { data } = await api.get("/providers", { params });
  return data;
}

export async function getVendorCategories() {
  const { data } = await api.get("/providers/categories");
  return data;
}

export async function getPublicVendorDetail(providerId) {
  const { data } = await api.get(`/providers/${providerId}`);
  return data;
}

export async function getPublicVendorServices(providerId) {
  const { data } = await api.get(`/providers/${providerId}/services`);
  return data;
}

export async function getAvailableServiceSlots(
  providerId,
  serviceId,
  date,
  resourceId = null
) {
  const params = { date };
  if (resourceId) params.resourceId = resourceId;
  const { data } = await api.get(
    `/providers/${providerId}/services/${serviceId}/slots`,
    { params }
  );
  return data;
}

export async function getMyEvents() {
  const { data } = await api.get("/events");
  return data;
}

export async function createBooking(payload, idempotencyKey) {
  const response = await api.post("/bookings", payload, {
    headers: {
      "Idempotency-Key": idempotencyKey,
    },
  });
  return {
    data: response.data,
    isReplay:
      String(response.headers?.["x-idempotent-replay"] || "").toLowerCase() ===
      "true",
  };
}

export async function getBookings(
  statusFilter = null,
  { limit = 20, offset = 0 } = {}
) {
  const params = { limit, offset };
  if (statusFilter && statusFilter !== "all") {
    params.status = statusFilter;
  }
  const { data } = await api.get("/bookings", { params });
  if (Array.isArray(data)) {
    return { items: data, total: data.length, limit: data.length || limit, offset: 0 };
  }
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    total: Number.isFinite(Number(data?.total)) ? Number(data.total) : 0,
    limit: Number.isFinite(Number(data?.limit)) ? Number(data.limit) : limit,
    offset: Number.isFinite(Number(data?.offset)) ? Number(data.offset) : offset,
  };
}

export async function updateBookingStatus(
  bookingId,
  status,
  { notes = null, reason = null } = {}
) {
  const body = { status };
  if (notes != null && String(notes).trim()) {
    body.notes = String(notes).trim();
  }
  if (reason != null && String(reason).trim()) {
    body.reason = String(reason).trim();
  }
  const { data } = await api.patch(`/bookings/${bookingId}/status`, body);
  return data;
}

export async function getProviderApplications(params = {}) {
  const { data } = await api.get("/providers/applications", { params });
  return data;
}

export async function reviewProviderApplication(
  applicationId,
  decision,
  rejectionReason = null
) {
  const payload = { decision };
  if (decision === "rejected") {
    payload.rejectionReason = String(rejectionReason || "").trim();
  }
  const { data } = await api.patch(
    `/providers/applications/${applicationId}/review`,
    payload
  );
  return data;
}
