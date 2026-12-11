import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

if (import.meta.env.MODE === "showcase") {
  const scheme = window.matchMedia("(prefers-color-scheme: dark)");
  const applyScheme = () => { document.documentElement.dataset.systemTheme = scheme.matches ? "dark" : "light"; };
  applyScheme();
  scheme.addEventListener("change", applyScheme);
  // In a srcdoc frame, a native fragment link can resolve against the host document.
  document.addEventListener("click", (event) => {
    if (event.defaultPrevented || !(event.target instanceof Element)) return;
    const hash = event.target.closest('a[href^="#/"]')?.getAttribute("href");
    if (!hash) return;
    event.preventDefault();
    window.location.hash = hash;
  });
}

const client = new QueryClient({ defaultOptions: {
  queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 },
} });
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <Tooltip.Provider delayDuration={160}><App /></Tooltip.Provider>
    </QueryClientProvider>
  </StrictMode>,
);
