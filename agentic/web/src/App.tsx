import {
  Activity, ArrowUpRight, BookOpen, ChartNoAxesCombined, ChevronDown, Database, Files, Info, LayoutGrid,
  MessageSquareText, Moon, Network, ShieldCheck, SlidersHorizontal, Sun, UserRound, ClipboardCheck,
  UserCheck,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiProvider, sampleData, useConnection } from "@/api/provider";
import type { Identity, Role } from "@/api/types";
import { Button, Chip, Drawer, ErrorMessage, Field, Select, preserveFocus } from "@/components/ui";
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
    { id: "ask", label: "Ask & threads", icon: MessageSquareText, screen: Workspace },
    { id: "explore", label: "Results explorer", icon: ChartNoAxesCombined, screen: Explore },
    { id: "approvals", label: "Approvals", icon: ClipboardCheck, screen: Approvals },
    { id: "review", label: "Review", icon: UserCheck, screen: Review },
    { id: "audit", label: "Audit reports", icon: ShieldCheck, screen: AuditScreen },
    { id: "records", label: "Evidence records", icon: Files, screen: Records },
    { id: "tuning", label: "Tuning", icon: SlidersHorizontal, screen: Tuning },
  ] },
  { title: "Catalogue", items: [
    { id: "runs", label: "Runs", icon: Database, screen: Runs },
    { id: "measures", label: "Measures", icon: LayoutGrid, screen: Measures },
    { id: "jobs", label: "Jobs", icon: Activity, screen: Jobs },
    { id: "methodology", label: "Methodology", icon: BookOpen, screen: Methodology },
    { id: "capabilities", label: "Capabilities", icon: Network, screen: Capabilities },
  ] },
  { title: "", items: [{ id: "about", label: "About", icon: Info, screen: About }] },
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
        {group.items.map(({ id, label, icon: Icon }) => <a key={id} href={href(id)}
          aria-current={page === id ? "page" : undefined} className="nav-link" title={label}>
          <Icon size={17} aria-hidden="true" /><span>{label}</span>
        </a>)}
      </div>)}
    </nav>
  </aside>;
}

function IdentityForm({ current, onSave }: { current: Identity; onSave: (value: Identity) => void }) {
  const [user, setUser] = useState(current.user);
  const [role, setRole] = useState(current.role);
  return <form className="stack" onSubmit={(event) => {
    event.preventDefault();
    if (user.trim()) onSave({ user: user.trim(), role });
  }}>
    <Field label="User"><input className="input" value={user} required maxLength={64} onChange={(event) => setUser(event.target.value)} /></Field>
    <Field label="Role"><Select value={role} onChange={(event) => setRole(event.target.value as Role)}>
      {roles.map((name) => <option key={name} value={name}>{titleCase(name)}</option>)}
    </Select></Field>
    <div><Button tone="primary" type="submit">Switch identity <ArrowUpRight size={15} /></Button></div>
  </form>;
}

export function App() {
  const { page, id } = useRoute();
  const { identity, setIdentity, signOut, revision, theme, setTheme } = usePreferences();
  const cache = useQueryClient();
  const connection = useConnection();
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
          {!sampleData && connection.status === "connected" && <Chip tone="positive">
            <span className="status-dot" />Live service
          </Chip>}
          <Button tone="ghost" className="identity-button" onClick={(event) => {
            preserveFocus(event.currentTarget);
            setRoleOpen(true);
          }} aria-label={`Switch role, current role ${identity.role}`}>
            <UserRound size={15} /><span>{titleCase(identity.role)}</span><ChevronDown size={13} />
          </Button>
          {import.meta.env.MODE !== "showcase" && <Button tone="ghost" className="icon-button" aria-label={theme === "light" ? "Use dark theme" : "Use light theme"}
            onClick={() => setTheme(theme === "light" ? "dark" : "light")}>
            {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
          </Button>}
        </div>
        </div>
        {sampleData && <div className="connection-banner sample-banner" role="status">
          <strong>Sample data</strong> · Nothing is sent to a service.
        </div>}
      </header>
      <main id="main" tabIndex={-1} className="app-content">
        <div className="connection-status" role="status" aria-live="polite">
          {sampleData ? null : connection.status === "connecting" ?
              <div className="connection-banner">Connecting to the AVK service. A response can take up to 20 seconds.</div> :
            connection.status === "connected" ? <span className="sr-only">Connected to the AVK service.</span> :
            <div className="connection-banner">
              <strong>{connection.status === "reconnecting" ?
                "Reconnecting. Results may be out of date." : "Service not reachable yet."}</strong>
              {connection.contact && <div>Last verified contact {new Date(connection.contact).toLocaleString()}.</div>}
              <div>{connection.nextRetry ? `Next retry at ${new Date(connection.nextRetry).toLocaleTimeString()}.` :
                "Checking the connection now."}</div>
              {connection.status === "unreachable" && <div>From the agentic folder, start the service with <code>avk-agents serve</code>.</div>}
              <Button onClick={connection.retry}>Retry connection</Button>
            </div>}
          {connection.changed && <div className="connection-banner">
            The service switched workspaces. Earlier results and selections were cleared. Your question text was kept.
          </div>}
        </div>
        <ErrorMessage error={connection.error} />
        {connection.api && <ApiProvider connection={{ ...connection, api: connection.api }}>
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
