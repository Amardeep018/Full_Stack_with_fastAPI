import { Loader2 } from "lucide-react";

function LoadingSpinner({ label = "Loading...", fullHeight = false }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col items-center justify-center gap-3 text-gray-600 ${
        fullHeight ? "min-h-[320px]" : "py-10"
      }`}
    >
      <Loader2 className="h-7 w-7 animate-spin text-rose-600" />
      <p className="text-sm font-medium">{label}</p>
    </div>
  );
}

export default LoadingSpinner;
