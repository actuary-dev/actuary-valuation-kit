import { useState } from "react";

/**
 * The item a screen opened by default. A list that reorders under the reader must not
 * swap what they are reading, so the first default stays until the route names an item.
 */
export function useHeld(chosen: string | undefined, fallback: string | undefined, settled = true) {
  const [held, setHeld] = useState<string>();
  const next = chosen ?? held ?? (settled ? fallback : undefined);
  if (next !== undefined && next !== held) setHeld(next);
  return next;
}
