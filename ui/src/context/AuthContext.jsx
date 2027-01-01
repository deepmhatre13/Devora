import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api/client.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [status, setStatus] = useState("loading"); // "loading" | "authenticated" | "anonymous"
  const [user, setUser] = useState(null);
  const [csrfToken, setCsrfToken] = useState("");
  const [sessionNotice, setSessionNotice] = useState("");

  const clearSession = useCallback((notice = "") => {
    setUser(null);
    setCsrfToken("");
    setStatus("anonymous");
    if (notice) setSessionNotice(notice);
  }, []);

  const refreshSession = useCallback(async () => {
    try {
      const data = await apiRequest("/v1/auth/session");
      setUser({ user_id: data.user_id, full_name: data.full_name, email: data.email });
      setCsrfToken(data.csrf_token || "");
      setStatus("authenticated");
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearSession();
      } else {
        setStatus("error");
      }
      return false;
    }
  }, [clearSession]);

  useEffect(() => {
    refreshSession();
  }, [refreshSession]);

  const request = useCallback(
    (path, options = {}) =>
      apiRequest(path, options, {
        csrfToken,
        onUnauthorized: () => clearSession("Your session expired. Please sign in again."),
      }),
    [csrfToken, clearSession]
  );

  const login = useCallback(async ({ email, password }) => {
    const data = await apiRequest("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setUser({ user_id: data.user_id, full_name: data.full_name, email: data.email });
    setCsrfToken(data.csrf_token || "");
    setStatus("authenticated");
    setSessionNotice("");
    return data;
  }, []);

  const register = useCallback(async ({ full_name, email, password, confirm_password }) => {
    const data = await apiRequest("/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ full_name, email, password, confirm_password }),
    });
    setUser({ user_id: data.user_id, full_name: data.full_name, email: data.email });
    setCsrfToken(data.csrf_token || "");
    setStatus("authenticated");
    setSessionNotice("");
    return data;
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiRequest("/v1/auth/logout", { method: "POST" }, { csrfToken });
    } finally {
      clearSession("");
    }
  }, [csrfToken, clearSession]);

  return (
    <AuthContext.Provider
      value={{
        status,
        user,
        csrfToken,
        sessionNotice,
        setSessionNotice,
        request,
        login,
        register,
        logout,
        refreshSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
