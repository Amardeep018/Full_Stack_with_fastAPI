import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  PieChart,
  Pie,
  Cell,
  Legend,
} from "recharts";

const COLORS = ["#E11D48", "#F59E0B", "#10B981", "#9CA3AF"];

const emptyMonthlyData = [];
const emptyStatusData = [];

function DashboardChart({
  bookingData = emptyMonthlyData,
  statusData = emptyStatusData,
}) {
  const hasStatusValues = statusData.some((entry) => entry.value > 0);

  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
      <div className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="mb-6">
          <h3 className="text-base font-semibold text-gray-900">
            Monthly Bookings
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            Booking activity over the last six months
          </p>
        </div>

        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={bookingData}
              margin={{ top: 10, right: 10, left: -20, bottom: 0 }}
            >
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="month"
                axisLine={false}
                tickLine={false}
                tick={{ fill: "#6B7280", fontSize: 12 }}
              />
              <YAxis
                allowDecimals={false}
                axisLine={false}
                tickLine={false}
                tick={{ fill: "#6B7280", fontSize: 12 }}
              />
              <Tooltip />
              <Bar
                dataKey="bookings"
                name="Bookings"
                fill="#E11D48"
                radius={[6, 6, 0, 0]}
                barSize={32}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="mb-6">
          <h3 className="text-base font-semibold text-gray-900">
            Booking Status
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            Overview of booking distribution
          </p>
        </div>

        <div className="h-72 w-full">
          {!hasStatusValues ? (
            <div className="flex h-full items-center justify-center text-center">
              <div>
                <p className="text-sm font-medium text-gray-700">
                  No bookings yet
                </p>
                <p className="mt-1 text-xs text-gray-500">
                  Status breakdown will appear once bookings are created.
                </p>
              </div>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={statusData}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={65}
                  outerRadius={100}
                  paddingAngle={3}
                >
                  {statusData.map((entry, index) => (
                    <Cell
                      key={entry.name}
                      fill={COLORS[index % COLORS.length]}
                    />
                  ))}
                </Pie>

                <Tooltip />
                <Legend verticalAlign="bottom" height={36} />
              </PieChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  );
}

export default DashboardChart;
