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

function readCsrfCookie(): string | null {
  if (typeof document === "undefined" || !document.cookie) return null;
  for (const part of document.cookie.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const name = part.slice(0, idx).trim();
    if (name === "csrf_token") {
      try {
        const val = decodeURIComponent(part.slice(idx + 1).trim());
        return val || null;
      } catch {
        return null;
      }
    }
  }
  return null;
}

// Browser authentication relies on HttpOnly cookies; attach X-CSRF-Token when present.
export function getAuthHeaders(): Record<string, string> {
  const csrf = readCsrfCookie();
  return csrf ? { "X-CSRF-Token": csrf } : {};
}

export function clearAuthToken(): void {}

export async function fetchAuthStatus(): Promise<{
  needs_setup: boolean;
  setup_token_required?: boolean;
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
    setup_token_required?: boolean;
    authenticated: boolean;
    user: AuthUser | null;
  }>;
}

export async function setupAccount(payload: {
  username: string;
  password: string;
  email?: string;
  setupToken?: string;
}): Promise<AuthResponse> {
  const { setupToken, ...bodyPayload } = payload;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const trimmedToken = setupToken?.trim();
  if (trimmedToken) {
    headers["X-Setup-Token"] = trimmedToken;
  }
  const res = await fetch(`${API_BASE}/auth/setup`, {
    method: "POST",
    headers,
    credentials: "include",
    body: JSON.stringify(bodyPayload),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    if (res.status === 403) {
      throw new Error(body.detail || "Invalid or missing setup token (403).");
    }
    throw new Error(body.detail || `Setup failed (${res.status})`);
  }
  const data = (await res.json()) as AuthResponse;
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
  return data;
}

export async function logout(): Promise<void> {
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

export async function changePassword(
  currentPassword: string,
  newPassword: string
): Promise<{ status: string }> {
  const res = await fetch(`${API_BASE}/auth/change-password`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || "Unable to update password.");
  }
  return res.json() as Promise<{ status: string }>;
}

export async function deleteAccount(
  currentPassword: string
): Promise<{ status: string; detail?: string }> {
  const res = await fetch(`${API_BASE}/auth/me`, {
    method: "DELETE",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ current_password: currentPassword }),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || "Unable to delete account.");
  }
  return res.json() as Promise<{ status: string; detail?: string }>;
}
