import { useEffect, useRef, useState } from "react";
import { handleWorkspaceStatusCheck, WorkspaceExpiredError } from "../services/terminal";

const WS_TOKEN_KEY = "mycodeai_codex_ws_token";
const WS_NAME_KEY = "mycodeai_codex_ws_name";

export function useWorkspaceSession() {
  const [activeWorkspaceToken, setActiveWorkspaceToken] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(WS_TOKEN_KEY);
    } catch {
      return null;
    }
  });
  const [activeWorkspaceName, setActiveWorkspaceName] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(WS_NAME_KEY);
    } catch {
      return null;
    }
  });
  const [wsError, setWsError] = useState<string | null>(null);
  const activeWorkspaceTokenRef = useRef<string | null>(activeWorkspaceToken);
  activeWorkspaceTokenRef.current = activeWorkspaceToken;

  useEffect(() => {
    const token = activeWorkspaceToken;
    if (!token) return;
    let cancelled = false;
    void handleWorkspaceStatusCheck(
      token,
      () => activeWorkspaceTokenRef.current,
      WS_TOKEN_KEY,
      (message) => {
        if (cancelled) return;
        try {
          sessionStorage.removeItem(WS_NAME_KEY);
        } catch {
          // ignore storage errors
        }
        setActiveWorkspaceToken(null);
        setActiveWorkspaceName(null);
        setWsError(message);
      },
      sessionStorage
    ).catch((err) => {
      if (cancelled) return;
      if (err instanceof WorkspaceExpiredError) return;
      if (activeWorkspaceTokenRef.current !== token) return;
      setWsError(err instanceof Error ? err.message : "Unable to verify workspace session.");
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return {
    activeWorkspaceToken,
    setActiveWorkspaceToken,
    activeWorkspaceName,
    setActiveWorkspaceName,
    wsError,
    setWsError,
  };
}
