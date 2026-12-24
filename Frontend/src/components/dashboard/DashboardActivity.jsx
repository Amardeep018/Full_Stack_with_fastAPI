import {
  CalendarCheck,
  CalendarDays,
  CreditCard,
  UserPlus,
  ShieldCheck,
  AlertCircle,
  Store,
  Clock,
} from "lucide-react";

function getActivityMeta(actionType = "") {
  if (actionType.includes("completed")) {
    return { icon: CreditCard, color: "bg-green-50 text-green-600" };
  }
  if (actionType.includes("booking")) {
    return { icon: CalendarCheck, color: "bg-blue-50 text-blue-600" };
  }
  if (actionType.includes("event")) {
    return { icon: CalendarDays, color: "bg-rose-50 text-rose-600" };
  }
  if (actionType.includes("provider") || actionType.includes("verification")) {
    return { icon: ShieldCheck, color: "bg-amber-50 text-amber-600" };
  }
  if (actionType.includes("service")) {
    return { icon: Store, color: "bg-indigo-50 text-indigo-600" };
  }
  if (actionType.includes("issue")) {
    return { icon: AlertCircle, color: "bg-red-50 text-red-600" };
  }
  if (actionType.includes("user")) {
    return { icon: UserPlus, color: "bg-purple-50 text-purple-600" };
  }
  return { icon: Clock, color: "bg-gray-100 text-gray-600" };
}

function DashboardActivity({ activities = [] }) {
  return (
    <section className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h3 className="text-base font-semibold text-gray-900">
            Recent Activity
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            Latest updates from your workspace
          </p>
        </div>

        <Clock size={19} className="text-gray-400" />
      </div>

      {activities.length === 0 ? (
        <div className="py-10 text-center">
          <p className="text-sm font-medium text-gray-700">
            No recent activity
          </p>
          <p className="mt-1 text-xs text-gray-500">
            New updates will appear here.
          </p>
        </div>
      ) : (
        <div className="space-y-5">
          {activities.map((activity) => {
            const meta = getActivityMeta(activity.action_type);
            const Icon = activity.icon || meta.icon;
            const color = activity.color || meta.color;

            return (
              <div key={activity.id} className="flex gap-3">
                <div
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${color}`}
                >
                  <Icon size={19} />
                </div>

                <div className="min-w-0 flex-1">
                  <h4 className="text-sm font-semibold text-gray-800">
                    {activity.title}
                  </h4>

                  <p className="mt-1 text-xs leading-5 text-gray-500">
                    {activity.description}
                  </p>

                  <p className="mt-2 text-xs text-gray-400">
                    {activity.time}
                  </p>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export default DashboardActivity;
