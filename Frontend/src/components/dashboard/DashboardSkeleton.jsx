
function DashboardSkeleton() {
  return (
    <div className="animate-pulse space-y-6">
      {/* Page heading */}
      <div className="space-y-2">
        <div className="h-7 w-48 rounded-lg bg-gray-200" />
        <div className="h-4 w-72 max-w-full rounded bg-gray-100" />
      </div>

      {/* Statistics cards */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <div
            key={index}
            className="rounded-2xl border border-gray-200 bg-white p-5"
          >
            <div className="flex items-center justify-between">
              <div className="h-4 w-28 rounded bg-gray-200" />
              <div className="h-10 w-10 rounded-xl bg-gray-100" />
            </div>

            <div className="mt-5 h-8 w-24 rounded bg-gray-200" />
            <div className="mt-4 h-3 w-32 rounded bg-gray-100" />
          </div>
        ))}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        {Array.from({ length: 2 }).map((_, index) => (
          <div
            key={index}
            className="rounded-2xl border border-gray-200 bg-white p-5"
          >
            <div className="h-5 w-40 rounded bg-gray-200" />
            <div className="mt-2 h-3 w-56 rounded bg-gray-100" />
            <div className="mt-8 h-56 rounded-xl bg-gray-100" />
          </div>
        ))}
      </div>

      {/* Recent activity */}
      <div className="rounded-2xl border border-gray-200 bg-white p-5">
        <div className="h-5 w-36 rounded bg-gray-200" />

        <div className="mt-6 space-y-5">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="flex items-center gap-3">
              <div className="h-10 w-10 shrink-0 rounded-xl bg-gray-200" />

              <div className="flex-1 space-y-2">
                <div className="h-4 w-40 max-w-full rounded bg-gray-200" />
                <div className="h-3 w-64 max-w-full rounded bg-gray-100" />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export default DashboardSkeleton;
