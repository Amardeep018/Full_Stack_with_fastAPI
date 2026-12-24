import { useEffect, useState } from "react";
import {
  Menu,
  Search,
  Bell,
  ChevronDown,
  UserRound,
  LogOut,
  CheckCheck,
} from "lucide-react";

import api from "../../services/api";

function DashboardHeader({
  onMenuClick,
  onLogout,
  user = {
    name: "User",
    role: "End User",
    email: "",
  },
}) {
  const [profileOpen, setProfileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searchOpen, setSearchOpen] = useState(false);

  const initials = (user.name || "")
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");

  const fetchNotifications = async () => {
    try {
      const response = await api.get("/notifications?limit=10");
      setNotifications(response.data?.items || []);
      setUnreadCount(response.data?.unread_count || 0);
    } catch {
      // Non-blocking header poll
    }
  };

  useEffect(() => {
    let active = true;
    api
      .get("/notifications?limit=10")
      .then((response) => {
        if (!active) return;
        setNotifications(response.data?.items || []);
        setUnreadCount(response.data?.unread_count || 0);
      })
      .catch(() => {
        // Non-blocking header fetch
      });
    return () => {
      active = false;
    };
  }, []);

  // Debounced live search
  useEffect(() => {
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      return undefined;
    }

    const timer = setTimeout(async () => {
      try {
        const response = await api.get("/dashboard/search", {
          params: { q: trimmed, limit: 8 },
        });
        setSearchResults(response.data?.results || []);
        setSearchOpen(true);
      } catch {
        setSearchResults([]);
      }
    }, 300);

    return () => clearTimeout(timer);
  }, [searchQuery]);

  const handleMarkAllRead = async () => {
    try {
      await api.patch("/notifications/read-all");
      setNotifications((prev) =>
        prev.map((item) => ({ ...item, is_read: true }))
      );
      setUnreadCount(0);
    } catch {
      // Ignore transient error
    }
  };

  const handleMarkOneRead = async (id) => {
    try {
      await api.patch(`/notifications/${id}/read`);
      setNotifications((prev) =>
        prev.map((item) =>
          item.id === id ? { ...item, is_read: true } : item
        )
      );
      setUnreadCount((prev) => Math.max(prev - 1, 0));
    } catch {
      // Ignore transient error
    }
  };

  return (
    <header className="sticky top-0 z-30 flex h-20 items-center justify-between gap-4 border-b border-gray-200 bg-white px-4 sm:px-6 lg:px-8">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onMenuClick}
          aria-label="Open sidebar"
          className="rounded-lg p-2 text-gray-600 transition hover:bg-gray-100 lg:hidden"
        >
          <Menu size={22} />
        </button>

        <div className="hidden min-w-0 sm:block">
          <h1 className="truncate text-lg font-semibold text-gray-900">
            Dashboard
          </h1>
          <p className="text-xs text-gray-500">
            Welcome back, {user.name}
          </p>
        </div>
      </div>

      {/* Live Search */}
      <div className="relative hidden max-w-md flex-1 md:block">
        <div className="relative">
          <Search
            size={18}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
          />
          <input
            type="search"
            value={searchQuery}
            onChange={(event) => {
              const value = event.target.value;
              setSearchQuery(value);
              if (!value.trim()) {
                setSearchResults([]);
                setSearchOpen(false);
              }
            }}
            onFocus={() => {
              if (searchResults.length > 0) setSearchOpen(true);
            }}
            onBlur={() => setTimeout(() => setSearchOpen(false), 180)}
            placeholder="Search events, vendors..."
            aria-label="Search dashboard"
            className="w-full rounded-xl border border-gray-200 bg-gray-50 py-2.5 pl-10 pr-4 text-sm text-gray-700 outline-none transition placeholder:text-gray-400 focus:border-rose-400 focus:bg-white focus:ring-2 focus:ring-rose-100"
          />
        </div>

        {searchOpen && (
          <div className="absolute left-0 right-0 top-full mt-2 max-h-80 overflow-y-auto rounded-xl border border-gray-200 bg-white p-2 shadow-lg">
            {searchResults.length === 0 ? (
              <p className="px-3 py-4 text-center text-xs text-gray-500">
                No matching results found.
              </p>
            ) : (
              searchResults.map((item) => (
                <div
                  key={`${item.type}-${item.id}`}
                  className="rounded-lg px-3 py-2.5 hover:bg-gray-50"
                >
                  <p className="text-sm font-medium text-gray-900">
                    {item.title}
                  </p>
                  <p className="text-xs text-gray-500">
                    {item.subtitle || item.type}
                  </p>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-2 sm:gap-4">
        {/* Notifications */}
        <div className="relative">
          <button
            type="button"
            aria-label="Notifications"
            onClick={() => {
              setProfileOpen(false);
              setNotifOpen((prev) => {
                const next = !prev;
                if (next) fetchNotifications();
                return next;
              });
            }}
            className="relative rounded-xl p-2.5 text-gray-600 transition hover:bg-gray-100"
          >
            <Bell size={20} />
            {unreadCount > 0 && (
              <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-rose-500 ring-2 ring-white" />
            )}
          </button>

          {notifOpen && (
            <div className="absolute right-0 top-full mt-2 w-80 rounded-xl border border-gray-200 bg-white p-3 shadow-lg">
              <div className="flex items-center justify-between border-b border-gray-100 px-1 pb-2">
                <p className="text-sm font-semibold text-gray-900">
                  Notifications ({unreadCount})
                </p>
                {unreadCount > 0 && (
                  <button
                    type="button"
                    onClick={handleMarkAllRead}
                    className="inline-flex items-center gap-1 text-xs font-medium text-rose-600 hover:text-rose-700"
                  >
                    <CheckCheck size={14} /> Mark all read
                  </button>
                )}
              </div>

              <div className="mt-2 max-h-72 space-y-1 overflow-y-auto">
                {notifications.length === 0 ? (
                  <p className="py-6 text-center text-xs text-gray-500">
                    No notifications yet.
                  </p>
                ) : (
                  notifications.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => !item.is_read && handleMarkOneRead(item.id)}
                      className={`w-full rounded-lg px-2.5 py-2 text-left transition hover:bg-gray-50 ${
                        item.is_read ? "opacity-70" : "bg-rose-50/50"
                      }`}
                    >
                      <p className="text-xs font-semibold text-gray-900">
                        {item.title}
                      </p>
                      <p className="mt-0.5 text-xs text-gray-600">
                        {item.message}
                      </p>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        {/* Profile Menu */}
        <div className="relative">
          <button
            type="button"
            onClick={() => {
              setNotifOpen(false);
              setProfileOpen((previous) => !previous);
            }}
            aria-expanded={profileOpen}
            aria-label="Toggle user profile menu"
            className="flex items-center gap-2 rounded-xl p-1.5 transition hover:bg-gray-100 sm:gap-3"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-rose-100 text-sm font-bold text-rose-700">
              {initials || <UserRound size={19} />}
            </div>

            <div className="hidden text-left sm:block">
              <p className="max-w-32 truncate text-sm font-semibold text-gray-800">
                {user.name}
              </p>
              <p className="text-xs text-gray-500">{user.role}</p>
            </div>

            <ChevronDown size={16} className="hidden text-gray-500 sm:block" />
          </button>

          {profileOpen && (
            <div className="absolute right-0 top-full mt-2 w-64 rounded-xl border border-gray-200 bg-white p-3 shadow-lg">
              <div className="border-b border-gray-100 px-2 pb-3">
                <p className="truncate text-sm font-semibold text-gray-900">
                  {user.name}
                </p>
                <p className="mt-1 truncate text-xs text-gray-500">
                  {user.email}
                </p>
                <p className="mt-2 text-xs font-medium text-rose-600">
                  {user.role}
                </p>
              </div>

              {onLogout && (
                <button
                  type="button"
                  onClick={() => {
                    setProfileOpen(false);
                    onLogout();
                  }}
                  className="mt-2 flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-sm font-medium text-red-600 transition hover:bg-red-50"
                >
                  <LogOut size={16} />
                  <span>Sign Out</span>
                </button>
              )}

              <button
                type="button"
                onClick={() => setProfileOpen(false)}
                className="mt-1 w-full rounded-lg px-2 py-2 text-left text-sm text-gray-600 transition hover:bg-gray-50"
              >
                Close menu
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

export default DashboardHeader;
