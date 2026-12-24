import * as Tooltip from "@radix-ui/react-tooltip";
import { ConfirmHost } from "@/components/confirm";
import { AssumptionsScreen } from "@/features/Assumptions";
import { AuditScreen } from "@/features/Audit";
import { CompareScreen } from "@/features/Compare";
import { ImportScreen } from "@/features/Import";
import { OperationsScreen } from "@/features/Operations";
import { PoliciesScreen } from "@/features/Policies";
import { ProductScreen } from "@/features/Product";
import { ResultsScreen } from "@/features/Results";
import { ReviewPackScreen } from "@/features/ReviewPack";
import { SetupScreen } from "@/features/Setup";
import { WorkspaceScreen } from "@/features/Workspace";
import { useScreen } from "@/shell/router";
import { Locked, SessionBar, useDraftSync } from "@/shell/SessionBar";
import { Sidebar, TopBar } from "@/shell/Shell";
import { useConnection } from "@/store/connection";

const SCREENS = {
  workspace: WorkspaceScreen,
  import: ImportScreen,
  setup: SetupScreen,
  product: ProductScreen,
  assumptions: AssumptionsScreen,
  policies: PoliciesScreen,
  results: ResultsScreen,
  compare: CompareScreen,
  audit: AuditScreen,
  packs: ReviewPackScreen,
  operations: OperationsScreen,
};

export function App() {
  const screen = useScreen();
  const Screen = SCREENS[screen];
  const locked = useConnection((s) => s.state === "locked");
  useDraftSync();
  if (locked) return <Locked />;
  return (
    <Tooltip.Provider>
      <div className="flex h-full">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <TopBar />
          <SessionBar />
          <main className="paper scroll-thin min-h-0 flex-1 overflow-auto p-4 lg:p-6">
            <div key={screen} className="rise mx-auto max-w-[1680px]">
              <Screen />
            </div>
          </main>
        </div>
      </div>
      <ConfirmHost />
    </Tooltip.Provider>
  );
}
