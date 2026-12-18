import { useEffect, useState } from "react";
import { fetchAuthStatus } from "../services/auth";

export type AuthState = "loading" | "authenticated" | "unauthenticated";
export type AuthView = "none" | "signin" | "signup" | "verify" | "otp" | "setup";

export function useAuthFlow() {
  const [authState, setAuthState] = useState<AuthState>("loading");
  const isAuthenticated = authState === "authenticated";
  const [authView, setAuthView] = useState<AuthView>("none");
  const [pendingEmail, setPendingEmail] = useState("");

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

  return {
    authState,
    setAuthState,
    isAuthenticated,
    authView,
    setAuthView,
    pendingEmail,
    setPendingEmail,
  };
}
