const rawBase = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "";
const API_BASE_URL = rawBase.replace(/\/+$/, "");

export interface AdminUserSummary {
  user_id: string;
  email: string | null;
  role: string;
  is_active: boolean;
}

function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function buildHeaders(includeCsrf = false): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (includeCsrf) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
  }
  return headers;
}

export async function listAdminUsers(): Promise<AdminUserSummary[]> {
  const res = await fetch(`${API_BASE_URL}/api/admin/users`, {
    method: "GET",
    credentials: "include",
    headers: buildHeaders(false),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.detail || "Failed to load users.");
  }
  return res.json();
}

export async function updateUserActiveStatus(
  userId: string,
  isActive: boolean
): Promise<AdminUserSummary> {
  const res = await fetch(`${API_BASE_URL}/api/admin/users/${encodeURIComponent(userId)}/status`, {
    method: "POST",
    credentials: "include",
    headers: buildHeaders(true),
    body: JSON.stringify({ is_active: isActive }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.detail || "Failed to update user status.");
  }
  return res.json();
}
