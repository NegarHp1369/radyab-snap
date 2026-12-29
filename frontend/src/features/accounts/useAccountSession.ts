import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { createDraftStore } from "./drafts";
import type { Session } from "./Login";

type ActiveSession = { data: Session; controller: AbortController };

export function useAccountSession() {
  const client = useQueryClient();
  const [drafts] = useState(createDraftStore);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [active, setActive] = useState<ActiveSession | null>(null);
  const endSession = useCallback(() => {
    active?.controller.abort();
    void client.cancelQueries();
    client.clear();
    setActive(null);
  }, [active, client]);

  const reauthenticate = useCallback(() => {
    setNeedsLogin(true);
    endSession();
  }, [endSession]);

  useEffect(() => {
    if (!active) return;
    const timer = window.setTimeout(
      reauthenticate,
      active.data.expires_in * 1000,
    );
    return () => window.clearTimeout(timer);
  }, [active, reauthenticate]);

  const logout = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      if (!active) return;
      const token = active.data.access_token;
      drafts.forget(active.data.user.id);
      endSession();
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
    setNeedsLogin(false);
    setActive({ data, controller: new AbortController() });
  }

  return {
    drafts,
    session: active?.data,
    sessionSignal: active?.controller.signal,
    signIn,
    reauthenticate,
    needsLogin,
    signOut: () => logout.mutate(),
    pending: logout.isPending,
    unconfirmed:
      logout.isError &&
      !(logout.error instanceof ApiError && logout.error.status === 401),
  };
}
