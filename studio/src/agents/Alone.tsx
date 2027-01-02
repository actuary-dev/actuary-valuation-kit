/** The agents without the rest of the studio, as on a server that several people use: the studio
 * itself answers one person on their own computer. */
import * as Tooltip from "@radix-ui/react-tooltip";
import { Moon, Sun } from "lucide-react";
import { useEffect } from "react";
import { request } from "@/api/client";
import { AgentDecisions } from "@/agents/Approvals";
import { AskScreen } from "@/agents/Ask";
import { ExploreScreen } from "@/agents/Explore";
import { Go, screenOf, type Page } from "@/agents/places";
import { ReviewScreen } from "@/agents/Review";
import { TuningScreen } from "@/agents/Tuning";
import { PageHeader } from "@/components/ui";
import { cn } from "@/lib/format";
import { Fence } from "@/shell/late";
import { useOpen, useScreen } from "@/shell/router";
import { Mark } from "@/shell/Shell";
import { useConnection } from "@/store/connection";
import { useStudio } from "@/store/studio";

const PAGES: [page: Page, name: string, Screen: () => React.ReactNode][] = [
  ["ask", "Ask with evidence", AskScreen],
  ["explore", "Explore", () => <ExploreScreen at={useOpen("explore") ?? ""} />],
  ["approvals", "Agent decisions", () => <><PageHeader title="Agent decisions" /><AgentDecisions /></>],
  ["review", "Review answers", ReviewScreen],
  ["tuning", "Tuning", TuningScreen],
];

export function Alone() {
  const screen = useScreen();
  const [page, name, Screen] = PAGES.find(([id]) => screenOf(id) === screen) ?? PAGES[0];
  const { theme, setTheme } = useStudio();
  const offline = useConnection((s) => s.state === "offline");
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => { document.title = `${name} · AVK Valuation Studio`; }, [name]);
  useEffect(() => {
    if (!offline) return;
    const probe = setInterval(() => void request("/api/agents/identity").catch(() => undefined), 2000);
    return () => clearInterval(probe);
  }, [offline]);
  const other = theme === "light" ? "dark" : "light";
  return <Tooltip.Provider>
    <div className="flex h-full flex-col">
      <header className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 bg-rail px-3 py-2.5 text-rail-text md:px-4 lg:px-6">
        <Mark className="size-8 shrink-0" />
        <span className="font-[family-name:var(--font-display)] text-[17px] font-semibold tracking-tight text-white">Valuation Studio</span>
        <nav aria-label="Screens" className="scroll-thin order-last flex w-full gap-1 overflow-x-auto md:order-none md:w-auto md:flex-1">
          {PAGES.map(([id, label]) => <Go key={id} page={id} aria-current={id === page ? "page" : undefined}
            className={cn("shrink-0 rounded-lg px-3 py-2 font-medium text-rail-text/85 no-underline hover:bg-rail-2 hover:text-white", id === page && "bg-rail-2 text-white")}>{label}</Go>)}
        </nav>
        <button className="ml-auto rounded-md p-2 hover:bg-rail-2" onClick={() => setTheme(other)} aria-label={`Use the ${other} theme`} title={`Use the ${other} theme`}>
          {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
        </button>
      </header>
      {offline && <p role="status" className="bg-warn-soft px-4 py-2 text-warn">The service does not answer. This page tries again by itself.</p>}
      <main aria-label={name} className="paper scroll-thin min-h-0 flex-1 overflow-auto p-3 md:p-4 lg:p-6">
        <div key={page} className="rise @container/main mx-auto flex max-w-[1680px] flex-col gap-4"><Fence what={name}><Screen /></Fence></div>
      </main>
    </div>
  </Tooltip.Provider>;
}
