
function DashboardStatCard({
  title,
  value,
  change,
  description,
  icon: Icon,
  trend = "up",
}) {
  const isPositive = trend === "up";

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm transition-shadow hover:shadow-md">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-sm font-medium text-gray-500">{title}</p>

          <h3 className="mt-3 text-2xl font-bold tracking-tight text-gray-900">
            {value}
          </h3>
        </div>

        {Icon && (
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-rose-50 text-rose-600">
            <Icon size={21} strokeWidth={1.8} />
          </div>
        )}
      </div>

      {(change || description) && (
        <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
          {change && (
            <span
              className={`font-semibold ${
                isPositive ? "text-green-600" : "text-red-600"
              }`}
            >
              {change}
            </span>
          )}

          {description && (
            <span className="text-gray-500">{description}</span>
          )}
        </div>
      )}
    </div>
  );
}

export default DashboardStatCard;

