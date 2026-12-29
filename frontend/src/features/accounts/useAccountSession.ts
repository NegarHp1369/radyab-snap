import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { Session } from "./Login";

type ActiveSession = { data: Session; controller: AbortController };

export function useAccountSession() {
  const client = useQueryClient();
  const [active, setActive] = useState<ActiveSession | null>(null);
  const clearSession = useCallback(() => {
    active?.controller.abort();
    void client.cancelQueries();
    client.clear();
    setActive(null);
  }, [active, client]);

  useEffect(() => {
    if (!active) return;
    const timer = window.setTimeout(
      clearSession,
      active.data.expires_in * 1000,
    );
    return () => window.clearTimeout(timer);
  }, [active, clearSession]);

  const logout = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      if (!active) return;
      const token = active.data.access_token;
      clearSession();
      // Logout must outlive the aborted reads and streams of the previous session.
      await apiJson<{ status: "ok" }>(apiPaths.logout, {
        method: "POST",
        token,
        signal: AbortSignal.timeout(8000),
      });
    },
  });

  function signIn(data: Session) {
    logout.reset();
    setActive({ data, controller: new AbortController() });
  }

  return {
    session: active?.data,
    sessionSignal: active?.controller.signal,
    signIn,
    clearSession,
    signOut: () => logout.mutate(),
    pending: logout.isPending,
    unconfirmed:
      logout.isError &&
      !(logout.error instanceof ApiError && logout.error.status === 401),
  };
}
