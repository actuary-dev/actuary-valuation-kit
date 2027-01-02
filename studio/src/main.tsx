import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { fromConsole } from "./agents/places";
import { App } from "./App";
import { unlock } from "./store/drafts";
import "./index.css";

const client = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

// A server that several people use serves this page for the agents alone, and marks it so.
const Alone = lazy(() => import("./agents/Alone").then((m) => ({ default: m.Alone })));
const alone = document.documentElement.dataset.only === "agents";

const moved = fromConsole(window.location) ?? (alone && window.location.pathname === "/" ? "/ask" : null);
if (moved) window.history.replaceState(null, "", moved);

// Opening the printed link in a tab that already shows the studio changes only the part after #.
window.addEventListener("hashchange", () => void unlock());

void unlock().then(() =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={client}>
        {alone ? <Suspense><Alone /></Suspense> : <App />}
      </QueryClientProvider>
    </StrictMode>,
  ),
);
