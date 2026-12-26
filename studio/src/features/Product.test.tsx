import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ProductInfo } from "@/api/types";
import { PolicyColumns } from "./Product";

let root: Root | undefined;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", () => new Promise(() => undefined)); // only the given data is shown
});
afterEach(() => {
  act(() => root?.unmount());
  root = undefined;
  vi.unstubAllGlobals();
});

it("the product page shows the columns that the product adds", () => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  const usual = { name: "Sum Assured", meaning: "The cover.", kind: "amount", required: true, note: "", values: {}, own: false };
  const added = { name: "Second Life Gender", meaning: "The gender of the second life.", kind: "code", required: false, note: "Where it is missing, 1 is used.", values: { 1: "Male", 2: "Female", Female: "Female" }, own: true };
  client.setQueryData(["import-products"], { products: [{ product: "TWO_LIVES", label: "Two lives", fields: [usual, added] }], unavailable: [] });
  const host = document.createElement("div");
  root = createRoot(host);
  act(() => root!.render(<QueryClientProvider client={client}><PolicyColumns product={{ code: "TWO_LIVES" } as ProductInfo} /></QueryClientProvider>));
  const rows = [...host.querySelectorAll("tbody tr")].map((row) => [...row.querySelectorAll("td")].map((cell) => cell.textContent));
  expect(rows).toEqual([
    ["Sum Assured", "Yes", "The cover.", "Money"],
    ["Second Life GenderAdded by this product", "No", "The gender of the second life.", "1 (Male), 2 (Female). Where it is missing, 1 is used."],
  ]);
});
