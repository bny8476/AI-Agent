import { useEffect, useState } from "react";
import { fetchAuthStatus } from "../services/auth";

export type AuthState = "loading" | "authenticated" | "unauthenticated";
export type AuthView = "none" | "signin" | "signup" | "verify" | "otp" | "setup";

export function useAuthFlow() {
  const [authState, setAuthState] = useState<AuthState>("loading");
  const isAuthenticated = authState === "authenticated";
  const [authView, setAuthView] = useState<AuthView>("none");
  const [pendingEmail, setPendingEmail] = useState("");
  const [authUserName, setAuthUserName] = useState("");

  useEffect(() => {
    let active = true;
    fetchAuthStatus()
      .then((res) => {
        if (!active) return;
        setAuthState(res.authenticated ? "authenticated" : "unauthenticated");
      })
      .catch(() => {
        if (!active) return;
        setAuthState("unauthenticated");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setAuthUserName("");
      return;
    }
    let active = true;
    const token =
      typeof localStorage !== "undefined" ? localStorage.getItem("mycodeai_token") : null;
    fetch("/api/auth/me", {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!active || !data?.username) return;
        setAuthUserName(data.username);
      })
      .catch(() => {
        // Keep empty rather than fabricating a username on failure
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated]);

  return {
    authState,
    setAuthState,
    isAuthenticated,
    authView,
    setAuthView,
    pendingEmail,
    setPendingEmail,
    authUserName,
    setAuthUserName,
  };
}
