const API_BASE = import.meta.env.VITE_DEVORA_API_URL || "";

export class ApiError extends Error {
  constructor(status, message, fieldErrors = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

export function normalizeFastApiDetail(detail) {
  if (!detail) return { message: "Request failed.", fieldErrors: {} };
  if (typeof detail === "string") {
    return { message: detail, fieldErrors: {} };
  }
  if (Array.isArray(detail)) {
    const fieldErrors = {};
    const messages = [];
    for (const item of detail) {
      if (!item || typeof item !== "object") continue;
      const rawMsg = String(item.msg || "Invalid value").replace(/^Value error,\s*/i, "");
      const loc = Array.isArray(item.loc) ? item.loc : [];
      const field = loc.length > 0 ? String(loc[loc.length - 1]) : null;
      if (field && field !== "body") {
        fieldErrors[field] = rawMsg;
      }
      messages.push(rawMsg);
    }
    return {
      message: messages[0] || "Please check your input and try again.",
      fieldErrors,
    };
  }
  return { message: "Request failed.", fieldErrors: {} };
}

export async function apiRequest(path, options = {}, { csrfToken = "", onUnauthorized } = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = {
    "Content-Type": "application/json",
    ...(method !== "GET" && csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
    ...(options.headers || {}),
  };

  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...options,
      method,
      credentials: "include",
      headers,
    });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError(0, "Can't reach the Devora API. Check that the backend is running.");
  }

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/v1/auth/")) {
      if (onUnauthorized) onUnauthorized();
      throw new ApiError(401, "Your session expired. Please sign in again.");
    }
    if (res.status === 413) {
      throw new ApiError(413, "Request is too large (max 64 KiB).");
    }
    const { message, fieldErrors } = normalizeFastApiDetail(data.detail);
    if (res.status === 429) {
      const hint = message.toLowerCase().includes("concurrent")
        ? " Runs that are waiting for a decision count toward your active-run limit."
        : "";
      throw new ApiError(429, `${message}${hint}`, fieldErrors);
    }
    if (res.status >= 500) {
      throw new ApiError(res.status, message || "Server error. Please try again.");
    }
    throw new ApiError(res.status, message, fieldErrors);
  }

  return data;
}
