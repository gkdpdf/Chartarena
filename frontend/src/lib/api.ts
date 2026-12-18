"use client";

const TOKEN_KEY = "chartarena.token";

// Locally the Next.js server proxies /api/* to FastAPI. On Vercel the browser calls the
// API host directly (set NEXT_PUBLIC_API_URL, e.g. https://chartarena-api.onrender.com).
export const API_BASE = `${(process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "")}/api`;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

function messageFrom(body: any, status: number): string {
  const d = body?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) {
    return d.map((e: any) => `${(e.loc ?? []).slice(1).join(".") || "input"}: ${e.msg}`).join("; ");
  }
  if (status === 429) return "Too many requests — please wait a moment.";
  return `Request failed (${status})`;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers, body, cache: "no-store" });
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    if (!res.ok) throw new ApiError(res.status, res.status >= 500 ? "The server is waking up or unavailable — try again in a moment." : `Request failed (${res.status})`);
  }
  if (!res.ok) {
    if (res.status === 401 && token) {
      setToken(null);
      window.dispatchEvent(new Event("chartarena:logout"));
    }
    throw new ApiError(res.status, messageFrom(data, res.status));
  }
  return data as T;
}
