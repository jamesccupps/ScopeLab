import { useCallback, useEffect, useState } from "react";
import {
  Activity, Bug, ChevronsUpDown, Crosshair, FileText, FolderOpen, Gauge, ListChecks, LogOut, Menu, MessagesSquare,
  Cpu, HelpCircle, KeyRound, Plus, RefreshCw, Send, Server, Shield, TerminalSquare,
} from "lucide-react";
import { api, loadSite } from "./api";
import { Modal, ToastHost, useToast } from "./ui";
import Login from "./pages/Login";
import Overview from "./pages/Overview";
import Targets from "./pages/Targets";
import Files from "./pages/Files";
import Findings from "./pages/Findings";
import Assets from "./pages/Assets";
import Jobs from "./pages/Jobs";
import Timeline from "./pages/Timeline";
import Handoffs from "./pages/Handoffs";
import Reports from "./pages/Reports";
import Chat from "./pages/Chat";
import Settings from "./pages/Settings";
import Models from "./pages/Models";
import Help from "./pages/Help";

const PAGES = [
  { id: "overview", label: "Overview", icon: Gauge, el: Overview, section: "Project" },
  { id: "chat", label: "Chat", icon: MessagesSquare, el: Chat },
  { id: "targets", label: "Targets", icon: Crosshair, el: Targets },
  { id: "files", label: "Files & evidence", icon: FolderOpen, el: Files },
  { id: "findings", label: "Findings", icon: Bug, el: Findings, section: "Results" },
  { id: "assets", label: "Assets", icon: Server, el: Assets },
  { id: "jobs", label: "Jobs", icon: TerminalSquare, el: Jobs },
  { id: "timeline", label: "Timeline", icon: Activity, el: Timeline, section: "Record" },
  { id: "handoffs", label: "Hand-offs", icon: Send, el: Handoffs },
  { id: "reports", label: "Reports", icon: FileText, el: Reports },
  { id: "models", label: "Local models", icon: Cpu, el: Models, section: "Setup" },
  { id: "settings", label: "Models & keys", icon: KeyRound, el: Settings },
  { id: "help", label: "Help", icon: HelpCircle, el: Help },
];

function useHashRoute(): [string, string] {
  const read = () => {
    const h = window.location.hash.replace(/^#\/?/, "");
    const [page, ...rest] = h.split("/");
    return [page || "overview", rest.join("/")] as [string, string];
  };
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function UtcClock() {
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return <span className="mono">{now.toISOString().slice(0, 19).replace("T", " ")} UTC</span>;
}

function ProjectSwitcher({ active, projects, onChange }: { active: string; projects: any[]; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const toast = useToast();
  const activate = async (n: string, d = "") => {
    try {
      const r = await api("/projects/active", { body: { name: n, description: d } });
      toast(r.created ? `Started project ${r.active}` : `Switched to ${r.active}`);
      setOpen(false);
      setCreating(false);
      setName("");
      setDesc("");
      onChange();
    } catch (e: any) {
      toast(e.message, "error");
    }
  };
  return (
    <div className="project-switch">
      <button className="project-btn" onClick={() => setOpen(!open)}>
        <Shield size={15} color="var(--accent)" />
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="tiny muted">Project</div>
          <div className="ellipsis" style={{ fontWeight: 600 }}>{active || "..."}</div>
        </div>
        <ChevronsUpDown size={14} className="muted" />
      </button>
      {open && (
        <div className="project-menu">
          {projects.map((p) => (
            <div key={p.name} className={`project-item ${p.name === active ? "active" : ""}`} onClick={() => activate(p.name)}>
              <div className="grow ellipsis">{p.name}</div>
              <span className="tiny muted">{p.open_findings} open</span>
            </div>
          ))}
          <div className="project-item" onClick={() => { setCreating(true); setOpen(false); }}>
            <Plus size={14} /> New project
          </div>
        </div>
      )}
      {creating && (
        <Modal
          title="New project"
          onClose={() => setCreating(false)}
          footer={<><button className="btn" onClick={() => setCreating(false)}>Cancel</button><button className="btn primary" disabled={!name.trim()} onClick={() => activate(name, desc)}>Start project</button></>}
        >
          <div className="muted small">One project per device, network, app or firmware image. Every chat, tool and file you add from now on goes into it.</div>
          <div className="field"><label>Name</label><input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="office-hvac-controller" onKeyDown={(e) => e.key === "Enter" && name.trim() && activate(name, desc)} /></div>
          <div className="field"><label>What it's about</label><input className="input" value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Siemens PXC at 192.168.50.20: what's exposed, firmware version" /></div>
        </Modal>
      )}
    </div>
  );
}

function Shell({ onSignOut }: { onSignOut: () => void }) {
  const [page, arg] = useHashRoute();
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => { setMenuOpen(false); }, [page, arg]);
  const [proj, setProj] = useState<{ active: string; projects: any[] }>({ active: "", projects: [] });
  const [kaliOk, setKaliOk] = useState<boolean | null>(null);
  const [epoch, setEpoch] = useState(0);
  const loadProjects = useCallback(async () => {
    try {
      setProj(await api("/projects"));
    } catch {}
  }, []);
  useEffect(() => {
    loadProjects();
  }, [loadProjects, epoch]);
  // A chat can switch the project too (project_set); follow it.
  useEffect(() => {
    const t = setInterval(async () => {
      try {
        const p = await api("/projects");
        setProj((old) => {
          if (old.active && p.active !== old.active) setEpoch((e) => e + 1);
          return p;
        });
      } catch {}
    }, 10000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    const check = () => api("/jobs?all=1").then((d) => setKaliOk(!d.error)).catch(() => setKaliOk(false));
    check();
    const t = setInterval(check, 15000);
    return () => clearInterval(t);
  }, []);
  const current = PAGES.find((p) => p.id === page) ?? PAGES[0];
  const Page = current.el as any;
  const signOut = async () => {
    await api("/auth/logout", { body: {} }).catch(() => {});
    onSignOut();
  };
  return (
    <div className={`shell ${menuOpen ? "menu-open" : ""}`}>
      {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} />}
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Shield size={16} /></div>
          <div>
            <div className="brand-name">ScopeLab</div>
            <div className="brand-sub">research console</div>
          </div>
        </div>
        <ProjectSwitcher active={proj.active} projects={proj.projects} onChange={() => setEpoch((e) => e + 1)} />
        <nav className="nav">
          {PAGES.map((p) => (
            <div key={p.id} style={{ display: "contents" }}>
              {p.section && <div className="nav-section">{p.section}</div>}
              <a href={`#/${p.id}`} className={p.id === current.id ? "active" : ""}>
                <p.icon size={16} /> {p.label}
              </a>
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="row"><span className={`dot ${kaliOk === null ? "" : kaliOk ? "ok" : "bad"}`} /> Kali tools {kaliOk === false ? "unreachable" : "online"}</div>
          <UtcClock />
          <button className="btn ghost sm" style={{ justifyContent: "flex-start", padding: "3px 0" }} onClick={signOut}><LogOut size={13} /> Sign out</button>
        </div>
      </aside>
      <main className="main">
        <div className="topbar">
          <button className="btn ghost sm mobile-only" title="Menu" onClick={() => setMenuOpen(true)}><Menu size={18} /></button>
          <ListChecks size={16} className="muted desktop-only" />
          <span className="crumb">{proj.active}</span>
          <span className="faint">/</span>
          <h1>{current.label}</h1>
        </div>
        <UpdateBar />
        <ScopeRequests />
        <div className="content">
          <Page key={`${current.id}-${proj.active}-${epoch}`} arg={arg} project={proj.active} onProjectsChanged={() => setEpoch((e) => e + 1)} />
        </div>
      </main>
    </div>
  );
}

/** After a deploy, an open page still runs the console it loaded: say so, and offer a reload. The page's own script
 * name (hashed by Vite) is compared with the server's; in the dev server there's no hashed script, so it stays quiet. */
function UpdateBar() {
  const [stale, setStale] = useState(false);
  useEffect(() => {
    const mine = (document.querySelector('script[type="module"][src*="assets/index-"]') as HTMLScriptElement | null)
      ?.getAttribute("src")?.replace(/^\.?\//, "") || "";
    if (!mine) return;
    const check = async () => {
      try {
        const v = await api("/version");
        if (v.ui && v.ui !== mine) setStale(true);
      } catch { /* signed out, offline or restarting: try again later */ }
    };
    check();
    const t = setInterval(check, 60000);
    const seen = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", seen);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", seen); };
  }, []);
  if (!stale) return null;
  return (
    <div className="update-bar">
      <RefreshCw size={14} /> The console was updated. This page is still the older version.
      <button className="btn primary sm" onClick={() => location.reload()}>Reload</button>
    </div>
  );
}

/** A model asked for a temporary allowance: the user approves or denies it here (on every page). */
function ScopeRequests() {
  const toast = useToast();
  const [pending, setPending] = useState<any[]>([]);
  const [mins, setMins] = useState<Record<string, number>>({});
  const load = useCallback(async () => {
    try { setPending((await api("/scope/requests")).pending || []); } catch { /* signed out or offline */ }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 4000); return () => clearInterval(t); }, [load]);
  const decide = async (r: any, approve: boolean) => {
    try {
      await api(`/scope/requests/${r.id}/decide`, { body: { approve, minutes: mins[r.id] || r.minutes } });
      toast(approve ? `Allowed ${r.value} for ${mins[r.id] || r.minutes} min` : `Denied ${r.value}`);
      load();
    } catch (e: any) { toast(e.message, "error"); }
  };
  if (!pending.length) return null;
  return (
    <div className="scope-requests">
      {pending.map((r) => (
        <div key={r.id} className="callout warn small scope-request">
          <div className="row wrap" style={{ gap: 6 }}>
            <Shield size={14} color="var(--amber)" />
            {r.kind === "relay" ? (
              <><b>{r.actor || "A model"} asks to relay</b> <span className="mono">{r.device}</span>'s own traffic to <span className="mono">{r.value}</span></>
            ) : (
              <><b>{r.actor || "A model"} asks to allow</b> <span className="mono">{r.value}</span></>
            )}
            <span className="pill">{r.kind === "name" ? "name only: never contacted" : r.kind === "relay" ? "relay" : r.kind === "client" ? "vendor client use" : "target"}</span>
          </div>
          {r.reason && <div className="mt">{r.reason}</div>}
          <div className="muted mt">{r.kind === "name"
            ? "It may appear in commands as text (for example written back into a device's settings); the lab still never connects to it."
            : r.kind === "client"
            ? `Lets the vendor_request tool send plain HTTPS requests to ${r.value} to use your own account there (its app API). No scanning or testing: it isn't a target. Account secrets come from Models & keys > Vendor accounts and are filled in by the console; models never see them.`
            : r.kind === "relay"
            ? `A relay on the LAN worker carries only ${r.device}'s own connections to ${r.value} and saves what passes. Only the relay can reach that server, on that port; it isn't a target, and the relay stops when this ends.`
            : "In scope for a while, then it ends by itself. Approve only a device or host you own or are authorized to test."}</div>
          <div className="row wrap mt" style={{ gap: 6 }}>
            <select className="select" style={{ width: 110 }} value={mins[r.id] || r.minutes} onChange={(e) => setMins({ ...mins, [r.id]: Number(e.target.value) })}>
              {[15, 30, 60, 120, 240, 480].concat([r.minutes]).filter((v, i, a) => a.indexOf(v) === i).sort((a, b) => a - b)
                .map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}
            </select>
            <button className="btn primary sm" onClick={() => decide(r, true)}>{r.kind === "name" ? "Allow the name" : r.kind === "relay" ? "Allow the relay" : r.kind === "client" ? "Allow client use" : "Approve: mine or authorized"}</button>
            <button className="btn sm" onClick={() => decide(r, false)}>Deny</button>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function App() {
  const [state, setState] = useState<{ setup_needed: boolean; signed_in: boolean } | null>(null);
  const [siteReady, setSiteReady] = useState(false);
  useEffect(() => {
    if (state?.signed_in) loadSite().then(() => setSiteReady(true));
  }, [state?.signed_in]);
  const check = useCallback(() => api("/auth/state").then(setState).catch(() => setState({ setup_needed: false, signed_in: false })), []);
  useEffect(() => {
    check();
    const out = () => setState((s) => (s ? { ...s, signed_in: false } : s));
    window.addEventListener("scopelab:signedout", out);
    return () => window.removeEventListener("scopelab:signedout", out);
  }, [check]);
  return (
    <ToastHost>
      {!state ? null : state.signed_in ? (siteReady ? <Shell onSignOut={check} /> : null) : <Login setup={state.setup_needed} onDone={check} />}
    </ToastHost>
  );
}
