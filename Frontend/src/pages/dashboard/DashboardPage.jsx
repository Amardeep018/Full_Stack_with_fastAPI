import { useCallback, useEffect, useState } from "react";
import {
  CalendarDays,
  ClipboardList,
  Wallet,
  Users,
  Store,
  Star,
  ShieldCheck,
  FileText,
  TrendingUp,
  AlertCircle,
  RefreshCw,
} from "lucide-react";

import api, { extractApiError } from "../../services/api";
import DashboardStatCard from "../../components/dashboard/DashboardStatCard";
import DashboardChart from "../../components/dashboard/DashboardChart";
import DashboardActivity from "../../components/dashboard/DashboardActivity";
import DashboardSkeleton from "../../components/dashboard/DashboardSkeleton";

const STAT_ICON_MAP = {
  total_events: CalendarDays,
  total_bookings: ClipboardList,
  total_spent: Wallet,
  saved_vendors: Store,
  total_services: Store,
  total_revenue: Wallet,
  average_rating: Star,
  total_users: Users,
  pending_verifications: ShieldCheck,
  reported_issues: FileText,
  total_providers: Store,
  platform_revenue: TrendingUp,
};

function DashboardPage() {
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");

  const fetchOverview = useCallback(async () => {
    setLoading(true);
    setErrorMessage("");

    try {
      const response = await api.get("/dashboard/overview");
      setOverview(response.data);
    } catch (error) {
      setErrorMessage(
        extractApiError(
          error,
          "Could not load dashboard data. Please try again."
        )
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .get("/dashboard/overview")
      .then((response) => {
        if (!active) return;
        setOverview(response.data);
      })
      .catch((error) => {
        if (!active) return;
        setErrorMessage(
          extractApiError(
            error,
            "Could not load dashboard data. Please try again."
          )
        );
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return <DashboardSkeleton />;
  }

  if (errorMessage) {
    return (
      <div className="rounded-2xl border border-red-200 bg-red-50 p-6">
        <div className="flex items-start gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
          <div>
            <h2 className="text-base font-semibold text-red-800">
              Unable to load dashboard
            </h2>
            <p className="mt-1 text-sm text-red-700">{errorMessage}</p>
            <button
              type="button"
              onClick={fetchOverview}
              className="mt-4 inline-flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-red-700"
            >
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const stats = overview?.stats || [];
  const monthlyBookings = overview?.charts?.monthly_bookings || [];
  const bookingStatus = overview?.charts?.booking_status || [];
  const recentActivity = overview?.recent_activity || [];

  return (
    <div className="space-y-8">
      {/* Page Heading */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-gray-900">
            {overview?.heading || "Overview"}
          </h2>

          <p className="mt-2 text-sm text-gray-500">
            {overview?.description || "Monitor your workspace activity."}
          </p>
        </div>

        <button
          type="button"
          onClick={fetchOverview}
          className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 shadow-sm transition hover:bg-gray-50"
        >
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {/* Statistics Cards */}
      <section>
        <div className="mb-5">
          <h3 className="text-lg font-semibold text-gray-900">
            Key Statistics
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            A live summary of your workspace.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {stats.map((stat) => (
            <DashboardStatCard
              key={stat.key || stat.title}
              title={stat.title}
              value={stat.value}
              change={stat.change}
              description={stat.description}
              trend={stat.trend}
              icon={STAT_ICON_MAP[stat.key] || CalendarDays}
            />
          ))}
        </div>
      </section>

      {/* Analytics */}
      <section>
        <div className="mb-5">
          <h3 className="text-lg font-semibold text-gray-900">
            Analytics
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            Track your platform activity and performance.
          </p>
        </div>

        <DashboardChart
          bookingData={monthlyBookings}
          statusData={bookingStatus}
        />
      </section>

      {/* Recent Activity */}
      <section>
        <DashboardActivity activities={recentActivity} />
      </section>
    </div>
  );
}

export default DashboardPage;
