export interface AuthUser {
  user_id: string;
  username: string;
  email?: string | null;
  role: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

// In-memory access token fallback (HttpOnly cookie is also set by backend)
let inMemoryToken: string | null = null;

export function getAuthHeaders(): Record<string, string> {
  return inMemoryToken ? { Authorization: `Bearer ${inMemoryToken}` } : {};
}

export function clearAuthToken(): void {
  inMemoryToken = null;
}

export async function fetchAuthStatus(): Promise<{
  needs_setup: boolean;
  authenticated: boolean;
  user: AuthUser | null;
}> {
  const res = await fetch(`${API_BASE}/auth/status`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(`Auth status failed (${res.status})`);
  return res.json() as Promise<{
    needs_setup: boolean;
    authenticated: boolean;
    user: AuthUser | null;
  }>;
}

export async function setupAccount(payload: {
  username: string;
  password: string;
  email?: string;
}): Promise<AuthResponse> {
  const res = await fetch(`${API_BASE}/auth/setup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || `Setup failed (${res.status})`);
  }
  const data = (await res.json()) as AuthResponse;
  inMemoryToken = data.access_token;
  return data;
}

export async function login(payload: {
  username: string;
  password: string;
}): Promise<AuthResponse> {
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || "Invalid username or password.");
  }
  const data = (await res.json()) as AuthResponse;
  inMemoryToken = data.access_token;
  return data;
}

export async function logout(): Promise<void> {
  inMemoryToken = null;
  await fetch(`${API_BASE}/auth/logout`, {
    method: "POST",
    credentials: "include",
  });
}

export async function fetchMe(): Promise<AuthUser> {
  const res = await fetch(`${API_BASE}/auth/me`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error("Not authenticated");
  return res.json() as Promise<AuthUser>;
}
