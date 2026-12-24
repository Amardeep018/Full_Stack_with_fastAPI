import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import api, {
  setAccessToken,
  setAuthExpiredHandler,
} from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const clearSession = useCallback(() => {
    setAccessToken(null);
    setUser(null);
  }, []);

  // Register handler so expired refresh cookies log out cleanly
  useEffect(() => {
    setAuthExpiredHandler(clearSession);
    return () => setAuthExpiredHandler(null);
  }, [clearSession]);

  // Restore session silently from HttpOnly refresh cookie on page load
  useEffect(() => {
    let active = true;

    async function restoreSession() {
      try {
        const response = await api.post("/auth/refresh");
        if (!active) return;
        setAccessToken(response.data?.access_token);
        setUser(response.data?.user || null);
      } catch {
        if (!active) return;
        setAccessToken(null);
        setUser(null);
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }

    restoreSession();

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async ({ email, password, rememberMe = false }) => {
    const response = await api.post("/auth/login", {
      email,
      password,
      rememberMe,
    });
    setAccessToken(response.data?.access_token);
    setUser(response.data?.user || null);
    return response.data?.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } catch {
      // Clear client state even if backend session was already expired
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const refreshUser = useCallback(async () => {
    const response = await api.get("/auth/me");
    setUser(response.data || null);
    return response.data;
  }, []);

  const value = useMemo(
    () => ({
      user,
      loading,
      isAuthenticated: Boolean(user),
      login,
      logout,
      refreshUser,
    }),
    [user, loading, login, logout, refreshUser]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside an AuthProvider");
  }
  return context;
}
