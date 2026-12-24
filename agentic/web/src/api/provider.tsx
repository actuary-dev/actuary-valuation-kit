import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient, type Query } from "@tanstack/react-query";
import { browserSession, usePreferences } from "@/state";
import { createHttpClient, probeService, retryDelay, type AgentApi } from "./client";
import { nextConnection, type Connection, type ConnectionEvent } from "./connection";
import type { Identity } from "./types";

declare const __AVK_SAMPLE__: boolean;
export const sampleData = __AVK_SAMPLE__;
type Mode = "demo" | "live";
const mode: Mode = sampleData ? "demo" : "live";
const initial: Connection = { status: "connecting" };
const checkMs = 15_000;
const ApiContext = createContext<{
  api: AgentApi; mode: Mode; identity: Identity; workspace?: string; canSend: boolean;
} | null>(null);

export function useConnection() {
  const { identity, revision, signOutCount } = usePreferences();
  const cache = useQueryClient();
  const [snapshot, setSnapshot] = useState({ revision, connection: initial });
  const [actions, setActions] = useState({ retry() {}, dismiss() {} });
  useEffect(() => {
    if (revision) cache.clear();
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let inFlight = false;
    let failures = 0;
    let connection = initial;
    const abort = new AbortController();
    const send = (event: ConnectionEvent) => {
      if (stopped) return;
      connection = nextConnection(connection, event);
      setSnapshot({ revision, connection });
    };
    const dismiss = () => send({ type: "dismissed" });

    if (__AVK_SAMPLE__) {
      void import("@/mocks/backend").then((module) => {
        const api = module.sampleClient(identity, signOutCount);
        send({ type: "answered", api, workspace: "recorded-sample" });
      }).catch((error: unknown) => {
        if (!stopped) setSnapshot({ revision, connection: { status: "unreachable", error } });
      });
      return () => { stopped = true; };
    }

    let workspace = browserSession.workspace();
    let api = liveClient();
    function liveClient(): AgentApi {
      const client: AgentApi = createHttpClient(identity, fetch, {
        canSend: () => !stopped && connection.status === "connected" && connection.api === client,
        unavailable: () => {
          if (!stopped && !inFlight && connection.status === "connected" && connection.api === client) offline();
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
      send({ type: "failed", error, retryAt: Date.now() + delay });
      if (connection.status === "refused") cache.clear();
      schedule(delay);
    }
    async function connect() {
      if (stopped || inFlight) return;
      clearTimeout(timer);
      inFlight = true;
      send({ type: "checking" });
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
        send({ type: "answered", api, workspace, at: Date.now(), changed });
        if (reconnecting && !changed) void cache.invalidateQueries();
        schedule(checkMs);
      } catch (error) {
        if (!stopped) offline(error);
      } finally {
        inFlight = false;
      }
    }
    const reconnect = () => void connect();
    setActions({ retry: reconnect, dismiss });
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
  return { connection: snapshot.revision === revision ? snapshot.connection : initial, ...actions };
}

export function ApiProvider({ connection, children }: {
  connection: { api: AgentApi; workspace?: string; status: Connection["status"]; mode?: Mode }; children: ReactNode;
}) {
  const identity = usePreferences((state) => state.identity);
  const { api, workspace, status } = connection;
  return <ApiContext.Provider value={{ api, mode: connection.mode ?? mode, workspace, identity, canSend: status === "connected" }}>
    {children}
  </ApiContext.Provider>;
}
/** False while the service is out of reach, when queries wait instead of loading. */
export const useOnline = () => useContext(ApiContext)?.canSend ?? true;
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
