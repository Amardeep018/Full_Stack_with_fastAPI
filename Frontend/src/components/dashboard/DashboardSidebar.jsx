

import { NavLink } from "react-router-dom";
import {
  LayoutDashboard,
  CalendarDays,
  Store,
  ClipboardList,
  MessageCircle,
  Wallet,
  Image,
  BarChart3,
  Users,
  ShieldCheck,
  Settings,
  Bell,
  Layers,
  X,
} from "lucide-react";

import { buildNavigationForRoles } from "../../utils/navigation";

const navigationByRole = {
  "End User": [
    { label: "Overview", path: "/dashboard", icon: LayoutDashboard },
    { label: "My Events", path: "/dashboard/events", icon: CalendarDays },
    { label: "Explore Vendors", path: "/catalog", icon: Store },
    { label: "My Bookings", path: "/dashboard/bookings", icon: ClipboardList },
    { label: "Messages", path: "/dashboard/messages", icon: MessageCircle },
    { label: "Wallet & Billing", path: "/dashboard/wallet", icon: Wallet },
    { label: "Media Vault", path: "/dashboard/media", icon: Image },
  ],

  "Service Provider": [
    { label: "Overview", path: "/dashboard", icon: LayoutDashboard },
    { label: "My Services", path: "/dashboard/services", icon: Store },
    { label: "Resources", path: "/dashboard/resources", icon: Layers },
    { label: "Bookings", path: "/dashboard/bookings", icon: ClipboardList },
    { label: "Messages", path: "/dashboard/messages", icon: MessageCircle },
    { label: "Notifications", path: "/dashboard/notifications", icon: Bell },
    { label: "Reports", path: "/dashboard/reports", icon: BarChart3 },
  ],

  Moderator: [
    { label: "Overview", path: "/dashboard", icon: LayoutDashboard },
    { label: "User Management", path: "/dashboard/users", icon: Users },
    { label: "Provider Verification", path: "/dashboard/verifications", icon: ShieldCheck },
    { label: "Bookings", path: "/dashboard/bookings", icon: ClipboardList },
    { label: "Reports", path: "/dashboard/reports", icon: BarChart3 },
    { label: "Notifications", path: "/dashboard/notifications", icon: Bell },
  ],

  "Super Admin": [
    { label: "Overview", path: "/dashboard", icon: LayoutDashboard },
    { label: "User Management", path: "/dashboard/users", icon: Users },
    { label: "Provider Verification", path: "/dashboard/verifications", icon: ShieldCheck },
    { label: "Bookings", path: "/dashboard/bookings", icon: ClipboardList },
    { label: "Reports & Analytics", path: "/dashboard/reports", icon: BarChart3 },
    { label: "Notifications", path: "/dashboard/notifications", icon: Bell },
    { label: "Settings", path: "/dashboard/settings", icon: Settings },
  ],
};

function DashboardSidebar({
  role = "End User",
  roleKey,
  roles,
  isOpen = true,
  onClose,
}) {
  const { items: navigation, displayLabels } = buildNavigationForRoles(
    navigationByRole,
    { role, roleKey, roles }
  );

  return (
    <>
      {isOpen && (
        <button
          type="button"
          aria-label="Close sidebar overlay"
          onClick={onClose}
          className="fixed inset-0 z-40 bg-black/40 lg:hidden"
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-gray-200 bg-white transition-transform duration-300 lg:static lg:z-auto lg:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-20 items-center justify-between border-b border-gray-100 px-6">
          <NavLink to="/dashboard" className="flex items-center gap-2">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-rose-600 text-lg font-bold text-white">
              W
            </div>

            <div>
              <h2 className="text-xl font-bold tracking-wide text-gray-900">
                WEDORA
              </h2>
              <p className="text-[10px] font-medium tracking-[2px] text-gray-500">
                EVENT PLANNER
              </p>
            </div>
          </NavLink>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close sidebar"
            className="rounded-lg p-2 text-gray-500 hover:bg-gray-100 lg:hidden"
          >
            <X size={20} />
          </button>
        </div>

        <div className="border-b border-gray-100 px-6 py-5">
          <p className="text-xs font-semibold uppercase tracking-wider text-gray-400">
            Workspace
          </p>

          <p className="mt-2 text-sm font-semibold text-gray-800">
            {role}
          </p>
          {displayLabels.length > 1 && (
            <p className="mt-1 text-[11px] text-gray-500">
              {displayLabels.join(" · ")}
            </p>
          )}
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-4 py-5">
          <p className="mb-3 px-3 text-xs font-semibold uppercase tracking-wider text-gray-400">
            Menu
          </p>

          {navigation.map((item) => {
            const Icon = item.icon;

            return (
              <NavLink
                key={item.path}
                to={item.path}
                end={item.path === "/dashboard"}
                onClick={onClose}
                className={({ isActive }) =>
                  `flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium transition-colors ${
                    isActive
                      ? "bg-rose-50 text-rose-700"
                      : "text-gray-600 hover:bg-gray-50 hover:text-gray-900"
                  }`
                }
              >
                <Icon size={19} strokeWidth={1.8} />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-gray-100 p-4">
          <div className="rounded-xl bg-gray-50 p-4">
            <p className="text-sm font-semibold text-gray-800">
              Need assistance?
            </p>
            <p className="mt-1 text-xs leading-5 text-gray-500">
              Contact our support team for help with your events.
            </p>
            <button
              type="button"
              className="mt-3 text-xs font-semibold text-rose-600 hover:text-rose-700"
            >
              Contact Support
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}

export default DashboardSidebar;
