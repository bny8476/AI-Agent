import { useEffect, useState } from "react";
import { fetchAuthStatus } from "../services/auth";

export type AuthState = "loading" | "authenticated" | "unauthenticated";
export type AuthView = "none" | "signin" | "signup" | "verify" | "otp" | "setup";

export function useAuthFlow() {
  const [authState, setAuthState] = useState<AuthState>("loading");
  const isAuthenticated = authState === "authenticated";
  const [setupTokenRequired, setSetupTokenRequired] = useState(false);
  const [authView, setAuthView] = useState<AuthView>("none");
  const [pendingEmail, setPendingEmail] = useState("");
  const [authUserName, setAuthUserName] = useState("");

  useEffect(() => {
    let active = true;
    fetchAuthStatus()
      .then((res) => {
        if (!active) return;
        setSetupTokenRequired(Boolean(res.setup_token_required));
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
    fetch("/api/auth/me", {
      credentials: "include",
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
    setupTokenRequired,
    authView,
    setAuthView,
    pendingEmail,
    setPendingEmail,
    authUserName,
    setAuthUserName,
  };
}
