import { useCatalog, useDescription } from "@/api/client";
import type { ProductInfo, TableEdit } from "@/api/types";
import { useDraft, useStudio } from "@/store/studio";

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The base run file, the draft over it and setters that keep only real differences. */
export function useRunSetup() {
  const { workspace, runFile, updateDraft } = useStudio();
  const description = useDescription(workspace, runFile);
  const catalog = useCatalog();
  const draft = useDraft();
  const raw = (description.data?.declared ?? {}) as Record<string, unknown>;

  const value = <T = unknown>(key: string): T => (key in draft.settings ? draft.settings[key] : raw[key]) as T;
  const isEdited = (key: string) => key in draft.settings;
  const setValue = (key: string, next: unknown) =>
    updateDraft((d) => {
      const settings = { ...d.settings };
      if (same(next, raw[key]) || (next === undefined && !(key in raw))) delete settings[key];
      else settings[key] = next === undefined ? null : next;
      return { ...d, settings };
    });
  const resetValue = (key: string) =>
    updateDraft((d) => {
      const settings = { ...d.settings };
      delete settings[key];
      return { ...d, settings };
    });

  const products = (value<string[]>("Products_to_run") ?? []).filter(Boolean);
  /** The built-in product behind each product: a product of your own follows its rules. */
  const madeFrom = (codes: string[]) => codes.map((code) => catalog.data?.[code]?.made_from ?? code);
  const productInfo: ProductInfo[] = products.map((code) => catalog.data?.[code]).filter((p): p is ProductInfo => !!p);

  const setTable = (name: string, edit: TableEdit | null) =>
    updateDraft((d) => {
      const tables = { ...d.tables };
      if (edit === null) delete tables[name];
      else tables[name] = edit;
      return { ...d, tables };
    });
  const setFile = (path: string, edit: TableEdit | null) =>
    updateDraft((d) => {
      const files = { ...d.files };
      if (edit === null) delete files[path];
      else files[path] = edit;
      return { ...d, files };
    });
  const setParameter = (column: string, name: string, next: number | null, stored: number | null) =>
    updateDraft((d) => {
      const parameters = { ...d.parameters, [column]: { ...(d.parameters[column] ?? {}) } };
      if (next === null || next === stored) delete parameters[column][name];
      else parameters[column][name] = next;
      if (!Object.keys(parameters[column]).length) delete parameters[column];
      return { ...d, parameters };
    });

  return {
    workspace,
    runFile,
    description,
    catalog: catalog.data,
    draft,
    raw,
    value,
    isEdited,
    setValue,
    resetValue,
    products,
    productInfo,
    madeFrom,
    setTable,
    setFile,
    setParameter,
    updateDraft,
  };
}
