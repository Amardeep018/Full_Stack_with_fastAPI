import api from "./api";

/**
 * Centralized API endpoints for Provider Resource Management,
 * Availability Configuration, and Service-to-Resource Assignment.
 */
export const PROVIDER_ENDPOINTS = {
  categories: "/providers/categories",
  myProfile: "/providers/me/profile",
  myResources: "/providers/me/resources",
  resourceById: (resourceId) => `/providers/me/resources/${resourceId}`,
  resourceAvailability: (resourceId) =>
    `/providers/me/resources/${resourceId}/availability`,
  resourceBlackouts: (resourceId) =>
    `/providers/me/resources/${resourceId}/blackouts`,
  resourceBlackoutById: (resourceId, blackoutId) =>
    `/providers/me/resources/${resourceId}/blackouts/${blackoutId}`,
  myServices: "/providers/me/services",
  services: "/providers/services",
  serviceById: (serviceId) => `/providers/services/${serviceId}`,
};

export async function getCategories() {
  const { data } = await api.get(PROVIDER_ENDPOINTS.categories);
  return data;
}

export async function getMyProviderProfile() {
  const { data } = await api.get(PROVIDER_ENDPOINTS.myProfile);
  return data;
}

export async function updateMyProviderTimezone(timezone) {
  const { data } = await api.patch(PROVIDER_ENDPOINTS.myProfile, { timezone });
  return data;
}

export async function getMyResources() {
  const { data } = await api.get(PROVIDER_ENDPOINTS.myResources);
  return data;
}

export async function getMyResourceById(resourceId) {
  const { data } = await api.get(PROVIDER_ENDPOINTS.resourceById(resourceId));
  return data;
}

export async function createMyResource(payload) {
  const { data } = await api.post(PROVIDER_ENDPOINTS.myResources, payload);
  return data;
}

export async function updateMyResource(resourceId, payload) {
  const { data } = await api.patch(
    PROVIDER_ENDPOINTS.resourceById(resourceId),
    payload
  );
  return data;
}

export async function getResourceAvailability(resourceId) {
  const { data } = await api.get(
    PROVIDER_ENDPOINTS.resourceAvailability(resourceId)
  );
  return data;
}

export async function saveResourceAvailability(resourceId, payload) {
  const { data } = await api.put(
    PROVIDER_ENDPOINTS.resourceAvailability(resourceId),
    payload
  );
  return data;
}

export async function getResourceBlackouts(resourceId) {
  const { data } = await api.get(
    PROVIDER_ENDPOINTS.resourceBlackouts(resourceId)
  );
  return data;
}

export async function createResourceBlackout(resourceId, payload) {
  const { data } = await api.post(
    PROVIDER_ENDPOINTS.resourceBlackouts(resourceId),
    payload
  );
  return data;
}

export async function deleteResourceBlackout(resourceId, blackoutId) {
  const { data } = await api.delete(
    PROVIDER_ENDPOINTS.resourceBlackoutById(resourceId, blackoutId)
  );
  return data;
}

export async function getMyServices() {
  const { data } = await api.get(PROVIDER_ENDPOINTS.myServices);
  return data;
}

export async function createService(payload) {
  const { data } = await api.post(PROVIDER_ENDPOINTS.services, payload);
  return data;
}

export async function updateService(serviceId, payload) {
  const { data } = await api.patch(
    PROVIDER_ENDPOINTS.serviceById(serviceId),
    payload
  );
  return data;
}

export async function deleteService(serviceId) {
  const { data } = await api.delete(PROVIDER_ENDPOINTS.serviceById(serviceId));
  return data;
}
