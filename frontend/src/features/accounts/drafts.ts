import { createContext } from "react";
import type { Session } from "./Login";

export type Draft = { text: string; clientId: string };

// One store per app instance. It survives React Query cleanup, never a page reload.
export function createDraftStore() {
  const entries = new Map<string, Draft>();
  const listeners = new Set<() => void>();
  function notify() {
    for (const listener of listeners) listener();
  }
  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    read: (key: string) => entries.get(key),
    edit(key: string, text: string) {
      if (text) entries.set(key, { text, clientId: crypto.randomUUID() });
      else entries.delete(key);
      notify();
    },
    confirm(key: string, sent: Draft) {
      if (entries.get(key) !== sent) return;
      entries.delete(key);
      notify();
    },
    forget(accountId: number) {
      for (const key of entries.keys()) {
        if (key.startsWith(accountId + ":")) entries.delete(key);
      }
      notify();
    },
  };
}

export type DraftStore = ReturnType<typeof createDraftStore>;
export const DraftContext = createContext<{
  user: Session["user"];
  store: DraftStore;
  signal: AbortSignal;
  reauthenticate: () => void;
} | null>(null);
