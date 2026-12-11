const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export async function fetchJson<T>(url: string): Promise<{ status: number; data: T }> {
  const res = await fetch(url, { credentials: "include" });
  const data = (await res.json()) as T;
  return { status: res.status, data };
}

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}
