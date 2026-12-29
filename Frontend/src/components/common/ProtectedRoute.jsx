import { Link, Navigate, useLocation } from "react-router-dom";
import { Loader2, ShieldAlert } from "lucide-react";

import { useAuth } from "../../context/AuthContext";

function ProtectedRoute({ children, allowedRoles }) {
  const { user, isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-50">
        <div className="flex flex-col items-center gap-3 text-gray-600">
          <Loader2 className="h-8 w-8 animate-spin text-rose-600" />
          <p className="text-sm font-medium">Checking your session...</p>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (Array.isArray(allowedRoles) && allowedRoles.length > 0) {
    const userRoleKeys = new Set([
      ...(user?.role_key ? [user.role_key] : []),
      ...(Array.isArray(user?.roles) ? user.roles : []),
    ]);
    const hasAccess = allowedRoles.some((roleKey) => userRoleKeys.has(roleKey));

    if (!hasAccess) {
      return (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6">
          <div className="flex items-start gap-3">
            <ShieldAlert className="mt-0.5 h-6 w-6 shrink-0 text-amber-700" />
            <div>
              <h2 className="text-base font-semibold text-amber-900">
                Access Restricted
              </h2>
              <p className="mt-1 text-sm text-amber-800">
                Your current role does not have permission to access this
                management section.
              </p>
              <Link
                to="/dashboard"
                className="mt-4 inline-flex items-center rounded-lg bg-amber-700 px-4 py-2 text-xs font-semibold text-white transition hover:bg-amber-800"
              >
                Return to Overview
              </Link>
            </div>
          </div>
        </div>
      );
    }
  }

  return children;
}

export default ProtectedRoute;
