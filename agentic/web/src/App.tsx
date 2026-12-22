import {
  Activity, BookOpen, ChartNoAxesCombined, ChevronDown, Database, Files, Info, LayoutGrid,
  MessageSquareText, Moon, Network, ShieldCheck, SlidersHorizontal, Sun, UserRound, ClipboardCheck,
  LoaderCircle, ShieldX, Unplug, UserCheck,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Connection } from "@/api/connection";
import { HttpError } from "@/api/client";
import { ApiProvider, sampleData, useConnection } from "@/api/provider";
import type { Identity, Role } from "@/api/types";
import { Button, Drawer, ErrorMessage, Field, Notice, Select, Status, preserveFocus } from "@/components/ui";
import { titleCase } from "@/lib/format";
import { href, useRoute, type Page } from "@/route";
import { usePreferences } from "@/state";
import { Workspace } from "@/screens/Workspace";
import { Explore } from "@/screens/Explore";
import { Approvals } from "@/screens/Approvals";
import { Review } from "@/screens/Review";
import { AuditScreen, Records } from "@/screens/Records";
import { Runs, Measures } from "@/screens/Runs";
import { About, Capabilities, Jobs, Methodology } from "@/screens/Reference";
import { Tuning } from "@/screens/Tuning";

const nav = [
  { title: "Workspace", items: [
    { id: "ask", label: "Ask & threads", short: "Ask", icon: MessageSquareText, screen: Workspace },
    { id: "explore", label: "Results explorer", short: "Explorer", icon: ChartNoAxesCombined, screen: Explore },
    { id: "approvals", label: "Approvals", short: "Approvals", icon: ClipboardCheck, screen: Approvals },
    { id: "review", label: "Review", short: "Review", icon: UserCheck, screen: Review },
    { id: "audit", label: "Audit reports", short: "Audit", icon: ShieldCheck, screen: AuditScreen },
    { id: "records", label: "Evidence records", short: "Evidence", icon: Files, screen: Records },
    { id: "tuning", label: "Tuning", short: "Tuning", icon: SlidersHorizontal, screen: Tuning },
  ] },
  { title: "Catalogue", items: [
    { id: "runs", label: "Runs", short: "Runs", icon: Database, screen: Runs },
    { id: "measures", label: "Measures", short: "Measures", icon: LayoutGrid, screen: Measures },
    { id: "jobs", label: "Jobs", short: "Jobs", icon: Activity, screen: Jobs },
    { id: "methodology", label: "Methodology", short: "Methods", icon: BookOpen, screen: Methodology },
    { id: "capabilities", label: "Capabilities", short: "Products", icon: Network, screen: Capabilities },
  ] },
  { title: "", items: [{ id: "about", label: "About", short: "About", icon: Info, screen: About }] },
] as const;
const roles: Role[] = ["viewer", "requester", "reviewer", "admin"];

function Sidebar({ page }: { page: Page }) {
  return <aside className="sidebar">
    <a className="brand" href={href("ask")} aria-label="Agent Console home">
      <span className="brand-mark"><ChartNoAxesCombined size={19} aria-hidden="true" /></span>
      <span className="brand-copy"><strong>Agent Console</strong><small>Actuary Valuation Kit</small></span>
    </a>
    <nav aria-label="Screens" className="nav-groups">
      {nav.map((group) => <div className="nav-group" key={group.title}>
        {group.title && <div className="nav-heading">{group.title}</div>}
        {group.items.map(({ id, label, short, icon: Icon }) => <a key={id} href={href(id)}
          aria-current={page === id ? "page" : undefined} className="nav-link" title={label}>
          <Icon size={17} aria-hidden="true" /><span className="nav-label">{label}</span>
          <span className="nav-short" aria-hidden="true">{short}</span>
        </a>)}
      </div>)}
    </nav>
  </aside>;
}

function IdentityForm({ current, onSave }: { current: Identity; onSave: (value: Identity) => void }) {
  const [user, setUser] = useState(current.user);
  const [role, setRole] = useState(current.role);
  const changed = Boolean(user.trim()) && (user.trim() !== current.user || role !== current.role);
  return <form className="stack" onSubmit={(event) => {
    event.preventDefault();
    if (changed) onSave({ user: user.trim(), role });
  }}>
    <Field label="User"><input className="input" value={user} required maxLength={64} onChange={(event) => setUser(event.target.value)} /></Field>
    <Field label="Role"><Select value={role} onChange={(event) => setRole(event.target.value as Role)}>
      {roles.map((name) => <option key={name} value={name}>{titleCase(name)}</option>)}
    </Select></Field>
    <div><Button tone="primary" type="submit" disabled={!changed}>Switch identity</Button></div>
    <p className="muted">Switching clears unsent questions and loaded results in this tab.</p>
  </form>;
}

const clock = (at: number) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

function ConnectionBanner({ connection, retry }: { connection: Connection; retry: () => void }) {
  if (connection.status === "connected") return <span className="sr-only">Connected to the AVK service.</span>;
  if (connection.status === "connecting") return <Notice tone="neutral"><LoaderCircle size={16} className="busy" aria-hidden="true" />
    <span>Connecting to the AVK service. A response can take up to 20 seconds.</span></Notice>;
  const { status, retryAt } = connection;
  return <Notice tone={status === "refused" ? "negative" : "warning"}>
    {status === "refused" ? <ShieldX size={16} aria-hidden="true" /> : <Unplug size={16} aria-hidden="true" />}
    <div className="stack-small">
      <strong>{status === "reconnecting" ? "Reconnecting. Results may be out of date." :
        status === "refused" ? "The service refused this identity." : "Service not reachable yet."}</strong>
      <span>{status === "refused" && "Switch identity, or ask an admin for access. "}
        {status === "unreachable" && <>From the agentic folder, start the service with <code>avk-agents serve</code>. </>}
        {status === "reconnecting" && connection.contact && `Last contact at ${clock(connection.contact)}. `}
        {retryAt ? `Next check at ${clock(retryAt)}.` : "Checking the connection now."}</span>
    </div>
    <Button className="notice-action" onClick={retry} disabled={!retryAt}>Retry connection</Button>
  </Notice>;
}

export function App() {
  const { page, id } = useRoute();
  const { identity, setIdentity, signOut, signedOut, dismissSignedOut, revision, theme, setTheme } = usePreferences();
  const cache = useQueryClient();
  const { connection, retry, dismiss } = useConnection();
  const [roleOpen, setRoleOpen] = useState(false);
  const active = nav.flatMap((group) => [...group.items]).find((item) => item.id === page) ?? nav[0].items[0];
  const Screen = active.screen;
  useEffect(() => {
    if (import.meta.env.MODE !== "showcase") document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => { document.title = `${active.label} · Agent Console`; }, [active.label]);

  return <div className="app-shell">
    <a className="skip" href="#main" onClick={(event) => {
      event.preventDefault();
      document.getElementById("main")?.focus();
    }}>Skip to content</a>
    <div className="sidebar-rail"><Sidebar page={page} /></div>
    <div className="app-main">
      <header className="app-header">
        <div className="topbar">
        <div className="breadcrumb"><span>Agent Console</span><span aria-hidden="true">/</span><strong>{active.label}</strong></div>
        <div className="topbar-actions">
          {!sampleData && <Status value={connection.status === "refused" ? "access_refused" : connection.status} />}
          <Button tone="ghost" className="identity-button" onClick={(event) => {
            preserveFocus(event.currentTarget);
            setRoleOpen(true);
          }} aria-label={`Switch role, current role ${identity.role}`}>
            <UserRound size={15} /><span className="identity-name">{identity.user}</span><span>{titleCase(identity.role)}</span><ChevronDown size={13} aria-hidden="true" />
          </Button>
          {import.meta.env.MODE !== "showcase" && <Button tone="ghost" className="icon-button" aria-label={theme === "light" ? "Use dark theme" : "Use light theme"}
            onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
            {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
          </Button>}
        </div>
        </div>
        {sampleData && <div className="connection-banner sample-banner" role="status">
          <Database size={14} aria-hidden="true" /><strong>Sample data</strong><span>Recorded answers from an invented book. Nothing is sent to a service.</span>
        </div>}
      </header>
      <main id="main" tabIndex={-1} className="app-content">
        <div className="connection-status" role="status" aria-live="polite">
          {!sampleData && <ConnectionBanner connection={connection} retry={retry} />}
          {"changed" in connection && connection.changed && <Notice>
            <span>The service switched workspaces. Earlier results and selections were cleared. Your question text was kept.</span>
            <Button className="notice-action" onClick={dismiss}>Dismiss</Button>
          </Notice>}
          {signedOut && <Notice tone="teal">
            <span>{signedOut === "idle" ? "Signed out after 30 minutes without activity." : "Signed out."} You
              are now {identity.user}, {titleCase(identity.role).toLowerCase()}.</span>
            <Button className="notice-action" onClick={dismissSignedOut}>Dismiss</Button>
          </Notice>}
        </div>
        <ErrorMessage error={"error" in connection && connection.error instanceof HttpError ? connection.error : undefined} />
        {"api" in connection && <ApiProvider connection={connection}>
          <Screen key={JSON.stringify([page, revision, connection.workspace])} id={id} />
        </ApiProvider>}
      </main>
    </div>
    <Drawer title="Switch identity" description="Set the user and role sent to the AVK service."
      open={roleOpen} modal onClose={() => setRoleOpen(false)}>
      {roleOpen && <div className="stack">
        <IdentityForm current={identity} onSave={(value) => {
          cache.clear(); setIdentity(value); setRoleOpen(false);
        }} />
        <Button onClick={() => { cache.clear(); signOut(); setRoleOpen(false); }}>Sign out of this browser</Button>
      </div>}
    </Drawer>
  </div>;
}
