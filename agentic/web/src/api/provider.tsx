import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient, type Query } from "@tanstack/react-query";
import { browserSession, usePreferences } from "@/state";
import { createHttpClient, probeService, retryDelay, type AgentApi } from "./client";
import type { Identity } from "./types";

declare const __AVK_SAMPLE__: boolean;
export const sampleData = __AVK_SAMPLE__;
type Connection = {
  api?: AgentApi; mode: "demo" | "live"; workspace?: string;
  status: "connecting" | "connected" | "reconnecting" | "unreachable";
  contact?: number; nextRetry?: number; changed?: boolean; error?: unknown;
};
const initial: Connection = { status: "connecting", mode: sampleData ? "demo" : "live" };
const checkMs = 15_000;
const ApiContext = createContext<{
  api: AgentApi; mode: Connection["mode"]; identity: Identity; workspace?: string; canSend: boolean;
} | null>(null);

export function useConnection() {
  const { identity, revision, signOutCount } = usePreferences();
  const cache = useQueryClient();
  const [snapshot, setSnapshot] = useState({ revision, connection: initial });
  const [retry, setRetry] = useState<() => void>(() => () => {});
  useEffect(() => {
    if (revision) cache.clear();
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let inFlight = false;
    let failures = 0;
    let connection = initial;
    const abort = new AbortController();
    const update = (next: Connection) => {
      if (stopped) return;
      connection = next;
      setSnapshot({ revision, connection });
    };

    if (__AVK_SAMPLE__) {
      void import("@/mocks/backend").then((module) => {
        const api = module.sampleClient(identity, signOutCount);
        update({ ...initial, status: "connected", api, workspace: "recorded-sample" });
      }).catch((error: unknown) => update({ ...initial, status: "unreachable", error }));
      return () => { stopped = true; };
    }

    let workspace = browserSession.workspace();
    let api = liveClient();
    function liveClient(): AgentApi {
      const client: AgentApi = createHttpClient(identity, fetch, {
        canSend: () => !stopped && connection.api === client && connection.status === "connected",
        unavailable: () => {
          if (!stopped && !inFlight && connection.api === client && connection.status === "connected") {
            offline();
          }
        },
      });
      return client;
    }
    function schedule(ms: number) {
      clearTimeout(timer);
      timer = setTimeout(() => void connect(), ms);
    }
    function offline(error?: unknown) {
      const delay = retryDelay(++failures);
      update({ ...connection, status: connection.contact ? "reconnecting" : "unreachable",
        error, nextRetry: Date.now() + delay });
      schedule(delay);
    }
    async function connect() {
      if (stopped || inFlight) return;
      clearTimeout(timer);
      inFlight = true;
      if (connection.status === "reconnecting" || connection.status === "unreachable") {
        update({ ...connection, nextRetry: undefined });
      }
      try {
        const info = await probeService(api, abort.signal);
        if (stopped) return;
        const changed = workspace !== undefined && info.workspace_id !== undefined &&
          workspace !== info.workspace_id;
        if (changed) {
          browserSession.moveWorkspace(workspace!, info.workspace_id!, identity.user);
          cache.clear();
          api = liveClient();
        }
        workspace = info.workspace_id;
        if (workspace) browserSession.saveWorkspace(workspace);
        const reconnecting = connection.status === "reconnecting";
        failures = 0;
        update({ ...initial, api, workspace, status: "connected", contact: Date.now(),
          changed: changed || connection.changed });
        if (reconnecting && !changed) void cache.invalidateQueries();
        schedule(checkMs);
      } catch (error) {
        if (!stopped) offline(error);
      } finally {
        inFlight = false;
      }
    }
    const reconnect = () => void connect();
    setRetry(() => reconnect);
    window.addEventListener("focus", reconnect);
    window.addEventListener("online", reconnect);
    void connect();
    return () => {
      stopped = true;
      abort.abort();
      clearTimeout(timer);
      window.removeEventListener("focus", reconnect);
      window.removeEventListener("online", reconnect);
    };
  }, [cache, identity, revision, signOutCount]);
  return { ...(snapshot.revision === revision ? snapshot.connection : initial), retry };
}

export function ApiProvider({ connection, children }: {
  connection: Connection & { api: AgentApi }; children: ReactNode;
}) {
  const identity = usePreferences((state) => state.identity);
  const { api, mode, workspace, status } = connection;
  return <ApiContext.Provider value={{ api, mode, workspace, identity, canSend: status === "connected" }}>
    {children}
  </ApiContext.Provider>;
}
export function useApi() {
  const context = useContext(ApiContext);
  if (!context) throw new Error("The Agent Console connection is required.");
  return context;
}
export function useApiQuery<T>(
  key: readonly unknown[], fetch: (api: AgentApi) => Promise<T>,
  options: { enabled?: boolean; refetchInterval?: number | ((query: Query<T>) => number | false) } = {},
) {
  const { api, identity, mode, workspace, canSend } = useApi();
  return useQuery({ queryKey: [mode, identity.user, identity.role, ...key, { workspace }],
    queryFn: () => fetch(api), ...options, enabled: canSend && options.enabled !== false });
}
