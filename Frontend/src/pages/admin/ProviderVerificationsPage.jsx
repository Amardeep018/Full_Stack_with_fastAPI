import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  XCircle,
  ShieldCheck,
  RefreshCw,
  Search,
  MailCheck,
  MailWarning,
  X,
} from "lucide-react";

import {
  getProviderApplications,
  reviewProviderApplication,
} from "../../services/bookingApi";
import { extractApiError, extractErrorCode } from "../../services/api";
import PageHeader from "../../components/common/PageHeader";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";

const STATUS_BADGES = {
  pending: "unbookable",
  approved: "active",
  rejected: "unconfigured",
};

function ProviderVerificationsPage() {
  const [applications, setApplications] = useState([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [searchText, setSearchText] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionSuccess, setActionSuccess] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionCode, setActionCode] = useState(null);
  const [submittingId, setSubmittingId] = useState(null);

  const [rejectTarget, setRejectTarget] = useState(null);
  const [rejectionReason, setRejectionReason] = useState("");
  const [rejectFormError, setRejectFormError] = useState("");

  const fetchApplications = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const params = { page: 1, page_size: 50 };
      if (statusFilter !== "all") params.status = statusFilter;
      if (searchText.trim()) params.search = searchText.trim();
      const data = await getProviderApplications(params);
      setApplications(Array.isArray(data?.items) ? data.items : []);
      setTotal(Number(data?.total || 0));
    } catch (error) {
      setApplications([]);
      setTotal(0);
      setLoadError(
        extractApiError(error, "Could not load provider applications.")
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, searchText]);

  useEffect(() => {
    let active = true;
    const params = { page: 1, page_size: 50 };
    if (statusFilter !== "all") params.status = statusFilter;
    if (searchText.trim()) params.search = searchText.trim();

    getProviderApplications(params)
      .then((data) => {
        if (!active) return;
        setApplications(Array.isArray(data?.items) ? data.items : []);
        setTotal(Number(data?.total || 0));
        setLoadError("");
      })
      .catch((error) => {
        if (!active) return;
        setApplications([]);
        setTotal(0);
        setLoadError(
          extractApiError(error, "Could not load provider applications.")
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [statusFilter, searchText]);

  const handleApprove = async (application) => {
    if (submittingId) return;
    setSubmittingId(application.id);
    setActionSuccess("");
    setActionError("");
    setActionCode(null);

    try {
      await reviewProviderApplication(application.id, "approved");
      setActionSuccess(
        `Approved "${application.business_name}". Vendor profile and default resource created.`
      );
      await fetchApplications();
    } catch (error) {
      setActionError(
        extractApiError(error, "Could not approve provider application.")
      );
      setActionCode(extractErrorCode(error));
    } finally {
      setSubmittingId(null);
    }
  };

  const handleConfirmReject = async (event) => {
    event.preventDefault();
    if (!rejectTarget || submittingId) return;

    const trimmed = rejectionReason.trim();
    if (!trimmed) {
      setRejectFormError("Please enter a rejection reason.");
      return;
    }

    setSubmittingId(rejectTarget.id);
    setRejectFormError("");
    setActionSuccess("");
    setActionError("");
    setActionCode(null);

    try {
      await reviewProviderApplication(rejectTarget.id, "rejected", trimmed);
      setActionSuccess(`Rejected "${rejectTarget.business_name}".`);
      setRejectTarget(null);
      setRejectionReason("");
      await fetchApplications();
    } catch (error) {
      setActionError(
        extractApiError(error, "Could not reject provider application.")
      );
      setActionCode(extractErrorCode(error));
      setRejectTarget(null);
      setRejectionReason("");
    } finally {
      setSubmittingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Provider Verification"
        description="Review verified service provider applications before granting catalog and booking access."
        actions={
          <button
            type="button"
            onClick={fetchApplications}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 shadow-sm transition hover:bg-gray-50 disabled:opacity-60"
          >
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-gray-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center gap-1 rounded-xl border border-gray-200 bg-gray-50 p-1">
          {["pending", "approved", "rejected", "all"].map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setStatusFilter(key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold capitalize transition ${
                statusFilter === key
                  ? "bg-gray-900 text-white"
                  : "text-gray-600 hover:bg-white"
              }`}
            >
              {key}
            </button>
          ))}
        </div>

        <div className="relative w-full max-w-xs">
          <Search
            size={15}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400"
          />
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Search business, email, city..."
            className="w-full rounded-xl border border-gray-200 bg-gray-50 py-2 pl-9 pr-3 text-xs text-gray-800 outline-none focus:border-rose-400 focus:bg-white focus:ring-2 focus:ring-rose-100"
          />
        </div>
      </div>

      {actionSuccess && <ErrorAlert variant="success" message={actionSuccess} />}
      {actionError && <ErrorAlert message={actionError} code={actionCode} />}
      {loadError && (
        <ErrorAlert
          title="Unable to load applications"
          message={loadError}
          onRetry={fetchApplications}
        />
      )}

      {loading ? (
        <LoadingSpinner label="Loading provider applications..." fullHeight />
      ) : applications.length === 0 ? (
        <EmptyState
          icon={ShieldCheck}
          title={
            statusFilter === "pending"
              ? "No pending applications"
              : "No applications match this filter"
          }
          description="New service provider applications will appear here once submitted."
        />
      ) : (
        <div className="space-y-4">
          <p className="text-xs font-medium text-gray-500">
            Showing {applications.length} of {total} application
            {total !== 1 ? "s" : ""}
          </p>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {applications.map((app) => {
              const isBusy = submittingId === app.id;
              const canReview = app.status === "pending";
              const emailVerified = Boolean(app.email_verified);

              return (
                <article
                  key={app.id}
                  className="rounded-2xl border border-gray-200 bg-white p-5 shadow-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h3 className="truncate text-base font-semibold text-gray-900">
                        {app.business_name}
                      </h3>
                      <p className="mt-0.5 text-xs text-gray-500">
                        {app.service_category} • {app.business_location}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge
                        variant={STATUS_BADGES[app.status] || "neutral"}
                      >
                        {app.status.toUpperCase()}
                      </StatusBadge>
                      <StatusBadge
                        variant={emailVerified ? "active" : "unconfigured"}
                      >
                        {emailVerified ? (
                          <span className="inline-flex items-center gap-1">
                            <MailCheck size={12} /> Email Verified
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1">
                            <MailWarning size={12} /> Unverified
                          </span>
                        )}
                      </StatusBadge>
                    </div>
                  </div>

                  <dl className="mt-4 grid grid-cols-1 gap-2 rounded-xl bg-gray-50 p-3 text-xs sm:grid-cols-2">
                    <div>
                      <dt className="text-gray-500">Contact Person</dt>
                      <dd className="font-medium text-gray-900">
                        {app.contact_person}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-gray-500">Phone</dt>
                      <dd className="font-medium text-gray-900">{app.phone}</dd>
                    </div>
                    <div className="sm:col-span-2">
                      <dt className="text-gray-500">Email</dt>
                      <dd className="font-medium text-gray-900">{app.email}</dd>
                    </div>
                  </dl>

                  <p className="mt-3 text-xs leading-5 text-gray-600">
                    {app.business_description}
                  </p>

                  {app.rejection_reason && (
                    <p className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
                      <span className="font-semibold">Rejection reason:</span>{" "}
                      {app.rejection_reason}
                    </p>
                  )}

                  {canReview && (
                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-4">
                      {!emailVerified && (
                        <p className="text-[11px] font-medium text-amber-800">
                          Email OTP must be verified before approval.
                        </p>
                      )}
                      <div className="ml-auto flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={isBusy || Boolean(submittingId)}
                          onClick={() => {
                            setRejectTarget(app);
                            setRejectionReason("");
                            setRejectFormError("");
                          }}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 transition hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <XCircle size={14} /> Reject
                        </button>
                        <button
                          type="button"
                          disabled={
                            !emailVerified || isBusy || Boolean(submittingId)
                          }
                          onClick={() => handleApprove(app)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-green-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-green-700 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <CheckCircle2 size={14} />
                          {isBusy ? "Processing..." : "Approve"}
                        </button>
                      </div>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </div>
      )}

      {rejectTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="reject-modal-title"
        >
          <form
            onSubmit={handleConfirmReject}
            className="w-full max-w-md rounded-2xl border border-gray-200 bg-white p-6 shadow-xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="reject-modal-title"
                  className="text-base font-semibold text-gray-900"
                >
                  Reject &ldquo;{rejectTarget.business_name}&rdquo;
                </h3>
                <p className="mt-1 text-xs text-gray-500">
                  Provide a clear reason that will be shared with the applicant.
                </p>
              </div>
              <button
                type="button"
                disabled={Boolean(submittingId)}
                onClick={() => setRejectTarget(null)}
                aria-label="Close modal"
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
              >
                <X size={18} />
              </button>
            </div>

            <div className="mt-4">
              <label
                htmlFor="rejection-reason"
                className="mb-1.5 block text-xs font-medium text-gray-700"
              >
                Rejection Reason *
              </label>
              <textarea
                id="rejection-reason"
                rows={4}
                maxLength={500}
                value={rejectionReason}
                onChange={(e) => {
                  setRejectionReason(e.target.value);
                  setRejectFormError("");
                }}
                placeholder="Explain why this application cannot be approved..."
                className="w-full resize-none rounded-xl border border-gray-200 px-3 py-2 text-sm text-gray-800 outline-none focus:border-red-400 focus:ring-2 focus:ring-red-100"
              />
              {rejectFormError && (
                <p className="mt-1 text-xs text-red-600">{rejectFormError}</p>
              )}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={Boolean(submittingId)}
                onClick={() => setRejectTarget(null)}
                className="rounded-xl border border-gray-200 bg-white px-4 py-2 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={Boolean(submittingId)}
                className="rounded-xl bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-60"
              >
                {submittingId ? "Rejecting..." : "Confirm Rejection"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default ProviderVerificationsPage;
