/** Who may decide a pending card (interfaces §7: the service's decider rules). */
import type { Identity, PendingInterrupt } from "./types";

export function mayDecide(identity: Identity, item: PendingInterrupt, owner?: string) {
  return item.required_role === "reviewer" || item.kind === "approve_override"
    ? identity.role === "reviewer" || identity.role === "admin"
    : identity.role !== "viewer" && (identity.role !== "requester" || !owner || owner === identity.user);
}
