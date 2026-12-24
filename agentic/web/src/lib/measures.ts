import { useApiQuery } from "@/api/provider";
import type { Measure } from "@/api/types";
import { columnLabel } from "./names";

/** The live semantic layer names a measure in its description; recorded catalogues may carry a label. */
export const measureName = (item: Measure) => item.label ?? item.description ?? columnLabel(item.key);

/** A measure's plain name from its key. Until the catalogue is read, the key in words. */
export function useMeasureNames(enabled = true) {
  const { data } = useApiQuery(["measures", undefined], (api) => api.measures(), { enabled });
  return (key: string) => {
    const known = data?.find((item) => item.key === key);
    return known ? measureName(known) : columnLabel(key);
  };
}
