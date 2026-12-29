import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MapPin, Search, Star, Store, ArrowRight, Globe } from "lucide-react";

import { useAuth } from "../../context/AuthContext";
import {
  getPublicVendors,
  getVendorCategories,
} from "../../services/bookingApi";
import { extractApiError } from "../../services/api";
import LoadingSpinner from "../../components/common/LoadingSpinner";
import EmptyState from "../../components/common/EmptyState";
import StatusBadge from "../../components/common/StatusBadge";
import ErrorAlert from "../../components/common/ErrorAlert";

function VendorCatalogPage() {
  const { isAuthenticated } = useAuth();
  const [vendors, setVendors] = useState([]);
  const [categories, setCategories] = useState([]);
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    getVendorCategories()
      .then((res) => {
        if (Array.isArray(res?.categories)) setCategories(res.categories);
      })
      .catch(() => {});
  }, []);

  const fetchVendors = useCallback(async () => {
    setLoading(true);
    setErrorMessage("");
    try {
      const params = { page: 1, page_size: 40 };
      if (category) params.category = category;
      if (search.trim()) params.search = search.trim();
      const data = await getPublicVendors(params);
      setVendors(Array.isArray(data?.items) ? data.items : []);
      setTotal(Number(data?.total || 0));
    } catch (error) {
      setVendors([]);
      setTotal(0);
      setErrorMessage(extractApiError(error, "Could not load vendors."));
    } finally {
      setLoading(false);
    }
  }, [category, search]);

  useEffect(() => {
    let active = true;
    const params = { page: 1, page_size: 40 };
    if (category) params.category = category;
    if (search.trim()) params.search = search.trim();

    getPublicVendors(params)
      .then((data) => {
        if (!active) return;
        setVendors(Array.isArray(data?.items) ? data.items : []);
        setTotal(Number(data?.total || 0));
        setErrorMessage("");
      })
      .catch((error) => {
        if (!active) return;
        setVendors([]);
        setTotal(0);
        setErrorMessage(extractApiError(error, "Could not load vendors."));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [category, search]);

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="border-b border-gray-200 bg-white">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link to="/catalog" className="flex items-center gap-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-rose-600 text-base font-bold text-white">
              W
            </div>
            <span className="text-lg font-bold tracking-wide text-gray-900">
              WEDORA
            </span>
          </Link>

          <nav className="flex items-center gap-2">
            {isAuthenticated ? (
              <Link
                to="/dashboard"
                className="rounded-xl bg-gray-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-gray-800"
              >
                Go to Dashboard
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  className="rounded-xl border border-gray-200 bg-white px-3.5 py-2 text-xs font-semibold text-gray-700 transition hover:bg-gray-50"
                >
                  Log In
                </Link>
                <Link
                  to="/register"
                  className="rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-700"
                >
                  Register
                </Link>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-gray-900 sm:text-3xl">
            Explore Verified Event Vendors
          </h1>
          <p className="mt-1.5 text-sm text-gray-500">
            Browse active providers, inspect bookable packages, and reserve real
            time slots.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 rounded-2xl border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-[1.5fr_1fr]">
          <div className="relative">
            <Search
              size={16}
              className="absolute left-3.5 top-1/2 -translate-y-1/2 text-gray-400"
            />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search vendors by name, city, or service..."
              className="w-full rounded-xl border border-gray-200 bg-gray-50 py-2.5 pl-10 pr-3 text-sm text-gray-800 outline-none focus:border-rose-400 focus:bg-white focus:ring-2 focus:ring-rose-100"
            />
          </div>

          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            aria-label="Filter by category"
            className="w-full rounded-xl border border-gray-200 bg-white px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-rose-400 focus:ring-2 focus:ring-rose-100"
          >
            <option value="">All Categories</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
        </div>

        {errorMessage && (
          <ErrorAlert
            title="Could not load catalog"
            message={errorMessage}
            onRetry={fetchVendors}
          />
        )}

        {loading ? (
          <LoadingSpinner label="Loading approved vendors..." fullHeight />
        ) : vendors.length === 0 ? (
          <EmptyState
            icon={Store}
            title="No active vendors found"
            description={
              search || category
                ? "Try adjusting your search or category filter."
                : "Approved service providers will appear here as soon as they are verified."
            }
          />
        ) : (
          <>
            <p className="text-xs font-medium text-gray-500">
              Showing {vendors.length} of {total} active vendor
              {total !== 1 ? "s" : ""}
            </p>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {vendors.map((vendor) => (
                <article
                  key={vendor.id}
                  className="flex flex-col rounded-2xl border border-gray-200 bg-white p-5 shadow-sm transition hover:shadow-md"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h2 className="truncate text-base font-semibold text-gray-900">
                        {vendor.business_name}
                      </h2>
                      <p className="mt-1 inline-flex items-center gap-1 text-xs text-gray-500">
                        <MapPin size={13} /> {vendor.business_location}
                      </p>
                    </div>
                    <StatusBadge variant="default">
                      {vendor.service_category}
                    </StatusBadge>
                  </div>

                  <p className="mt-3 line-clamp-3 flex-1 text-xs leading-5 text-gray-600">
                    {vendor.business_description}
                  </p>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-3">
                    <div className="flex items-center gap-3 text-[11px] text-gray-500">
                      <span className="inline-flex items-center gap-1 font-semibold text-gray-800">
                        <Star size={12} className="fill-amber-400 text-amber-400" />
                        {Number(vendor.rating_avg || 0).toFixed(1)} (
                        {vendor.rating_count || 0})
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Globe size={12} />
                        {vendor.timezone || "TZ unset"}
                      </span>
                    </div>

                    <Link
                      to={`/catalog/${vendor.id}`}
                      className="inline-flex items-center gap-1 rounded-xl bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-rose-700"
                    >
                      View &amp; Book <ArrowRight size={13} />
                    </Link>
                  </div>
                </article>
              ))}
            </div>
          </>
        )}
      </main>
    </div>
  );
}

export default VendorCatalogPage;
