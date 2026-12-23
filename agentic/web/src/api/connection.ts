/** The service connection as one state machine. See STATES.md. */
import { HttpError, type AgentApi } from "./client";

interface Session { api: AgentApi; workspace?: string; contact?: number; changed: boolean }
/** `retryAt` is absent while a check is under way. */
interface Retry { error?: unknown; retryAt?: number }
export type Connection =
  | { status: "connecting" }
  | { status: "connected" } & Session
  | { status: "reconnecting" } & Session & Retry
  | { status: "unreachable" } & Retry
  | { status: "refused" } & Retry;
export type ConnectionEvent =
  | { type: "checking" }
  | { type: "answered"; api: AgentApi; workspace?: string; at?: number; changed?: boolean }
  | { type: "failed"; error?: unknown; retryAt: number }
  | { type: "dismissed" };

export function nextConnection(state: Connection, event: ConnectionEvent): Connection {
  switch (event.type) {
    case "checking":
      return state.status === "connecting" || state.status === "connected" ? state : { ...state, retryAt: undefined };
    case "answered":
      return { status: "connected", api: event.api, workspace: event.workspace, contact: event.at,
        changed: Boolean(event.changed || ("changed" in state && state.changed)) };
    case "failed": {
      const { error, retryAt } = event;
      // An identity the service no longer accepts must not keep reading what it loaded earlier.
      if (error instanceof HttpError && [401, 403].includes(error.status)) return { status: "refused", error, retryAt };
      return state.status === "connected" || state.status === "reconnecting"
        ? { ...state, status: "reconnecting", error, retryAt } : { status: "unreachable", error, retryAt };
    }
    case "dismissed":
      return "changed" in state ? { ...state, changed: false } : state;
  }
}
