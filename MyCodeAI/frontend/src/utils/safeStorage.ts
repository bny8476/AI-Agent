/**
 * Safe browser localStorage helpers that never throw on SecurityError,
 * QuotaExceededError, or unavailable storage.
 */

export function safeGetItem(key: string, fallback: string | null = null): string | null {
  try {
    if (typeof window === "undefined") {
      return fallback;
    }
    const storage = window.localStorage;
    if (!storage) {
      return fallback;
    }
    const value = storage.getItem(key);
    return value === null ? fallback : value;
  } catch {
    return fallback;
  }
}

export function safeSetItem(key: string, value: string): boolean {
  try {
    if (typeof window === "undefined") {
      return false;
    }
    const storage = window.localStorage;
    if (!storage) {
      return false;
    }
    storage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}
