import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import LoginPage from "../pages/auth/LoginPage";
import RegisterPage from "../pages/auth/RegisterPage";
import ProviderRegisterPage from "../pages/auth/ProviderRegisterPage";

import ProtectedRoute from "../components/common/ProtectedRoute";
import DashboardLayout from "../components/dashboard/DashboardLayout";
import DashboardPage from "../pages/dashboard/DashboardPage";
import ProviderResourcesPage from "../pages/provider/ProviderResourcesPage";
import ResourceAvailabilityPage from "../pages/provider/ResourceAvailabilityPage";
import ProviderServicesPage from "../pages/provider/ProviderServicesPage";
import ProviderVerificationsPage from "../pages/admin/ProviderVerificationsPage";
import VendorCatalogPage from "../pages/catalog/VendorCatalogPage";
import VendorDetailPage from "../pages/catalog/VendorDetailPage";
import BookingsPage from "../pages/bookings/BookingsPage";

const PROVIDER_ADMIN_ROLES = ["service_provider", "super_admin"];
const STAFF_ROLES = ["moderator", "super_admin"];

function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Default Route */}
        <Route path="/" element={<Navigate to="/login" replace />} />

        {/* Authentication Routes */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route
          path="/provider/register"
          element={<ProviderRegisterPage />}
        />
        <Route path="/forgot-password" element={<LoginPage />} />
        <Route path="/reset-password" element={<LoginPage />} />

        {/* Public Vendor Catalog Routes */}
        <Route path="/catalog" element={<VendorCatalogPage />} />
        <Route path="/catalog/:providerId" element={<VendorDetailPage />} />

        {/* Protected Dashboard Routes */}
        <Route
          element={
            <ProtectedRoute>
              <DashboardLayout />
            </ProtectedRoute>
          }
        >
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route
            path="/dashboard/resources"
            element={
              <ProtectedRoute allowedRoles={PROVIDER_ADMIN_ROLES}>
                <ProviderResourcesPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/dashboard/resources/:resourceId/availability"
            element={
              <ProtectedRoute allowedRoles={PROVIDER_ADMIN_ROLES}>
                <ResourceAvailabilityPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/dashboard/services"
            element={
              <ProtectedRoute allowedRoles={PROVIDER_ADMIN_ROLES}>
                <ProviderServicesPage />
              </ProtectedRoute>
            }
          />
          <Route path="/dashboard/bookings" element={<BookingsPage />} />
          <Route
            path="/dashboard/verifications"
            element={
              <ProtectedRoute allowedRoles={STAFF_ROLES}>
                <ProviderVerificationsPage />
              </ProtectedRoute>
            }
          />
          <Route path="/dashboard/*" element={<DashboardPage />} />
        </Route>

        {/* Unknown Route */}
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default AppRouter;
