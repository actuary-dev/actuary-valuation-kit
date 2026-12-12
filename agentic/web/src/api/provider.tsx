import { createContext, useContext, type ReactNode } from "react";
import { useQuery, type Query } from "@tanstack/react-query";
import { usePreferences } from "@/state";
import { createHttpClient, selectBackend, type AgentApi } from "./client";
import type { Identity } from "./types";

type DemoStore = ReturnType<typeof import("@/mocks/backend").createDemoStore>;
let demo: Promise<DemoStore> | undefined;
let usingDemo = false;
function demoClient(identity: Identity) {
  demo ??= import("@/mocks/backend").then((module) => module.createDemoStore());
  return demo.then((store) => store.client(identity));
}
const ApiContext = createContext<{ api: AgentApi; mode: "demo" | "live"; identity: Identity } | null>(null);

export function useConnection() {
  const identity = usePreferences((state) => state.identity);
  return useQuery({
    queryKey: ["connection", identity.user, identity.role],
    queryFn: async () => {
      if (usingDemo || import.meta.env.MODE === "showcase" || import.meta.env.VITE_MOCK === "1") {
        return { mode: "demo" as const, api: await demoClient(identity) };
      }
      const connection = await selectBackend(createHttpClient(identity), () => demoClient(identity), false);
      usingDemo = connection.mode === "demo";
      return connection;
    },
    staleTime: Infinity,
    retry: false,
  });
}
export function ApiProvider({ connection, children }: {
  connection: { api: AgentApi; mode: "demo" | "live" }; children: ReactNode;
}) {
  const identity = usePreferences((state) => state.identity);
  return <ApiContext.Provider value={{ ...connection, identity }}>{children}</ApiContext.Provider>;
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
  const { api, identity, mode } = useApi();
  return useQuery({ queryKey: [mode, identity.user, identity.role, ...key], queryFn: () => fetch(api), ...options });
}
