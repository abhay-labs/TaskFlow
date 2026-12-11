import type { ApiErrorEnvelope, TokenResponse } from "@/types/stage2";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
let onUnauthorizedCallback: (() => void) | null = null;

export class ApiRequestError extends Error {
  status: number;
  code: string;
  requestId?: string | null;

  constructor(status: number, code: string, message: string, requestId?: string | null) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function registerUnauthorizedHandler(cb: (() => void) | null): void {
  onUnauthorizedCallback = cb;
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const parts = document.cookie.split(";").map((c) => c.trim());
  for (const part of parts) {
    if (part.startsWith(`${name}=`)) {
      return decodeURIComponent(part.slice(name.length + 1));
    }
  }
  return null;
}

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const csrf = readCookie("taskflow_csrf");
      const res = await fetch(apiUrl("/auth/refresh"), {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        },
        body: JSON.stringify({}),
      });
      if (!res.ok) {
        inMemoryAccessToken = null;
        return null;
      }
      const data = (await res.json()) as TokenResponse;
      inMemoryAccessToken = data.access_token;
      return data.access_token;
    } catch {
      inMemoryAccessToken = null;
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { skipAuth?: boolean; retryOn401?: boolean } = {},
): Promise<T> {
  const { skipAuth = false, retryOn401 = true, headers, ...init } = options;
  const reqHeaders = new Headers(headers);
  if (!reqHeaders.has("Content-Type") && init.body && typeof init.body === "string") {
    reqHeaders.set("Content-Type", "application/json");
  }
  if (!skipAuth && inMemoryAccessToken) {
    reqHeaders.set("Authorization", `Bearer ${inMemoryAccessToken}`);
  }
  const csrf = readCookie("taskflow_csrf");
  if (csrf && !reqHeaders.has("X-CSRF-Token")) {
    reqHeaders.set("X-CSRF-Token", csrf);
  }

  const res = await fetch(apiUrl(path), {
    ...init,
    credentials: "include",
    headers: reqHeaders,
  });

  if (res.status === 401 && !skipAuth && retryOn401 && !path.startsWith("/auth/")) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      return apiRequest<T>(path, { ...options, retryOn401: false });
    }
    if (onUnauthorizedCallback) onUnauthorizedCallback();
  }

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!res.ok) {
    const errEnv = parsed as Partial<ApiErrorEnvelope> | null;
    const code = errEnv?.error?.code ?? `http_${res.status}`;
    const message = errEnv?.error?.message ?? `Request failed with status ${res.status}`;
    throw new ApiRequestError(res.status, code, message, errEnv?.error?.request_id);
  }

  return parsed as T;
}

export async function fetchJson<T>(url: string): Promise<{ status: number; data: T }> {
  const res = await fetch(url, { credentials: "include" });
  const data = (await res.json()) as T;
  return { status: res.status, data };
}
