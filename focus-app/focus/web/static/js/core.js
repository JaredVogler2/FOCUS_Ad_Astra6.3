// One same-origin transport for reads and commands, including prefixed hosts.
const metadata = name => document.querySelector('meta[name="focus-' + name + '"]')?.content;
const base = metadata("base") || "";
const states = new Set(["ready", "unknown", "blocked", "stale", "empty"]);
const clock = new Intl.DateTimeFormat("en-US", {
  month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  timeZone: metadata("site-tz"), timeZoneName: "short"
});

export function fmtUtcAsSite(timestamp) {
  if (!timestamp) return "";
  const instant = new Date(timestamp);
  return Number.isNaN(instant.getTime()) ? "" : clock.format(instant);
}

export class ApiError extends Error {
  constructor(status, code, message, requestId) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export async function api(path, {body, signal} = {}) {
  const url = new URL(base + "/api/v1/" + path, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith(base + "/api/v1/")) {
    throw new ApiError(null, "INVALID_PATH", "Use a local API path.");
  }
  const options = {
    method: "GET", headers: {Accept: "application/json"},
    credentials: "same-origin", redirect: "error", cache: "no-store", signal
  };
  if (body !== undefined) {
    const token = metadata("csrf");
    if (!token) throw new ApiError(null, "UNAUTHENTICATED", "Sign in to send this request.");
    options.method = "POST";
    options.headers["X-CSRF-Token"] = token;
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(null, "NETWORK_ERROR", "Could not reach FOCUS. Check your connection and retry.");
  }
  const requestId = response.headers.get("X-Request-ID");
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const failure = payload?.error;
    throw new ApiError(response.status, failure?.code || "HTTP_ERROR",
      failure?.message || "The request failed.", failure?.request_id || requestId);
  }
  if (payload?.schema_version !== 1 || !states.has(payload.status)
      || !payload.data || !Array.isArray(payload.reasons)) {
    throw new ApiError(response.status, "INVALID_RESPONSE", "The response could not be read.", requestId);
  }
  if (path === "context") {
    const csrf = document.querySelector('meta[name="focus-csrf"]');
    if (csrf) csrf.content = payload.data.csrf_token || "";
  }
  return payload;
}
