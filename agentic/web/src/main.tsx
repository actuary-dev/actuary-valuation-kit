import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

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
