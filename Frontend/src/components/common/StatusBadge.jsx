const VARIANT_CLASSES = {
  active: "bg-green-50 text-green-700 border-green-200",
  inactive: "bg-gray-100 text-gray-600 border-gray-200",
  default: "bg-blue-50 text-blue-700 border-blue-200",
  bookable: "bg-emerald-50 text-emerald-700 border-emerald-200",
  unbookable: "bg-amber-50 text-amber-800 border-amber-200",
  unconfigured: "bg-red-50 text-red-700 border-red-200",
  neutral: "bg-gray-50 text-gray-700 border-gray-200",
};

function StatusBadge({ variant = "neutral", children }) {
  const classes = VARIANT_CLASSES[variant] || VARIANT_CLASSES.neutral;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${classes}`}
    >
      {children}
    </span>
  );
}

export default StatusBadge;
