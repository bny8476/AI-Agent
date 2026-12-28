/**
 * Safe browser localStorage and sessionStorage helpers that never throw on
 * SecurityError, QuotaExceededError, or unavailable storage.
 */

type StorageKind = "localStorage" | "sessionStorage";

function _getStorage(kind: StorageKind): Storage | null {
  if (typeof window === "undefined") {
    return null;
  }
  const storage = window[kind];
  return storage ?? null;
}

function _safeGet(kind: StorageKind, key: string, fallback: string | null): string | null {
  try {
    const storage = _getStorage(kind);
    if (!storage) {
      return fallback;
    }
    const value = storage.getItem(key);
    return value === null ? fallback : value;
  } catch {
    return fallback;
  }
}

function _safeSet(kind: StorageKind, key: string, value: string): boolean {
  try {
    const storage = _getStorage(kind);
    if (!storage) {
      return false;
    }
    storage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

function _safeRemove(kind: StorageKind, key: string): boolean {
  try {
    const storage = _getStorage(kind);
    if (!storage) {
      return false;
    }
    storage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

export function safeGetItem(key: string, fallback: string | null = null): string | null {
  return _safeGet("localStorage", key, fallback);
}

export function safeSetItem(key: string, value: string): boolean {
  return _safeSet("localStorage", key, value);
}

export function safeRemoveItem(key: string): boolean {
  return _safeRemove("localStorage", key);
}

export function safeSessionGetItem(key: string, fallback: string | null = null): string | null {
  return _safeGet("sessionStorage", key, fallback);
}

export function safeSessionSetItem(key: string, value: string): boolean {
  return _safeSet("sessionStorage", key, value);
}

export function safeSessionRemoveItem(key: string): boolean {
  return _safeRemove("sessionStorage", key);
}
