import { useState } from "react";
import { AlertTriangle, Circle, CheckCircle2, Crosshair, Loader2, X } from "lucide-react";
import { api, ago, fmtTime, SEVERITIES } from "../api";
import { Empty, ErrorLine, PageHead, Sev, Status, useData } from "../ui";

const SEV_COLOR: Record<string, string> = { critical: "var(--crit)", high: "var(--high)", medium: "var(--med)", low: "var(--low)", info: "var(--info)" };

const HIDE = "seclab.getting-started-hidden";

/** First steps for a new lab: a model to work with, a target, a first chat. Disappears when all are done (or hidden). */
function GettingStarted() {
  const { data } = useData(() => api("/getting-started"), [], 20000);
  const [hidden, setHidden] = useState(() => localStorage.getItem(HIDE) === "1");
  if (!data || hidden) return null;
  const steps = [
    { done: true, title: "Choose a passphrase", body: "Done: you're signed in. Only this computer (and devices you allow) can reach the console." },
    { done: data.local_models > 0 || data.keys.length > 0, title: "Get a model to work with",
      body: <>Download a local model sized to your graphics card on <a href="#/models">Local models</a> (one click), or add an API key for a cloud model under <a href="#/settings">Models &amp; keys</a>.</> },
    { done: data.targets > 0, title: "Add a target you may test",
      body: <>On <a href="#/targets">Targets</a>, add a device or network you own or have permission to test. The tools can't touch anything else. Not needed for analyzing files.</> },
    { done: data.chats > 0, title: "Start a chat",
      body: <>In <a href="#/chat">Chat</a>, pick your model and say what you want, e.g. "find out what runs on 192.168.1.50", or attach a capture or firmware file. <a href="#/help">Help</a> has more.</> },
  ];
  if (steps.every((x) => x.done)) return null;
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="card-head"><h3>Get started</h3>
        <span className="right small faint">{steps.filter((x) => x.done).length} of {steps.length} done</span>
        <button className="btn ghost sm" title="Hide this" onClick={() => { localStorage.setItem(HIDE, "1"); setHidden(true); }}><X size={13} /></button>
      </div>
      <div className="card-body col">
        {steps.map((x) => (
          <div key={x.title} className="row" style={{ alignItems: "flex-start", gap: 10 }}>
            {x.done ? <CheckCircle2 size={16} color="var(--ok)" style={{ flex: "none", marginTop: 1 }} /> : <Circle size={16} className="faint" style={{ flex: "none", marginTop: 1 }} />}
            <div className="small"><b style={x.done ? { color: "var(--muted)" } : undefined}>{x.title}</b>{!x.done && <div className="muted">{x.body}</div>}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Overview() {
  const { data, error } = useData(() => api("/overview"), [], 10000);
  if (!data) return <>{error ? <ErrorLine error={error} /> : <div className="muted">Loading...</div>}</>;
  const sev = data.severity || {};
  const totalOpen = SEVERITIES.reduce((n, s) => n + (sev[s] || 0), 0);
  const fw = data.kali?.firewall;
  const scopeCount = data.kali?.scope_entries?.filter((e: string) => !e.startsWith("exclude ")).length ?? 0;
  return (
    <>
      <PageHead title={data.project} sub={data.description || "No description yet."}>
        <a className="btn" href="#/chat">Continue in chat</a>
      </PageHead>
      <ErrorLine error={error} />
      <GettingStarted />

      <div className="grid g6">
        {SEVERITIES.map((s) => (
          <a key={s} className="card stat sev" style={{ ["--c" as any]: SEV_COLOR[s], color: "inherit", textDecoration: "none" }} href={`#/findings`}>
            <div className="label">{s}</div>
            <div className="value" style={{ color: sev[s] ? SEV_COLOR[s] : "var(--faint)" }}>{sev[s] || 0}</div>
            <div className="sub">open findings</div>
          </a>
        ))}
        <div className="card stat">
          <div className="label">Assets</div>
          <div className="value">{data.counts.assets}</div>
          <div className="sub">{data.counts.services} services · {data.counts.files} files</div>
        </div>
      </div>

      {totalOpen > 0 && (
        <div className="sevbar mt" title="Open findings by severity">
          {SEVERITIES.map((s) => sev[s] ? <span key={s} style={{ width: `${(100 * sev[s]) / totalOpen}%`, background: SEV_COLOR[s] }} /> : null)}
        </div>
      )}

      <div className="grid g3 mt">
        <div className="card">
          <div className="card-head"><Crosshair size={15} /><h3>Scope</h3><a className="right small" href="#/targets">Manage</a></div>
          <div className="card-body col">
            {scopeCount === 0 ? (
              <div className="callout warn small">No targets authorized yet. Nothing can be scanned until you add one.</div>
            ) : (
              <div><span style={{ fontSize: 22, fontWeight: 650 }}>{scopeCount}</span> <span className="muted">authorized target{scopeCount === 1 ? "" : "s"}</span></div>
            )}
            {fw ? (
              <div className="row small">
                {fw.errors?.length ? <AlertTriangle size={14} color="var(--bad)" /> : <CheckCircle2 size={14} color="var(--ok)" />}
                <span className="muted">Firewall applied {ago(fw.applied_at)}</span>
              </div>
            ) : (
              <div className="row small"><AlertTriangle size={14} color="var(--bad)" /> <span>Kali tools unreachable</span></div>
            )}
            {(fw?.warnings || []).map((w: string) => <div key={w} className="callout warn tiny">{w}</div>)}
            {(fw?.errors || []).map((w: string) => <div key={w} className="callout bad tiny">{w}</div>)}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><Loader2 size={15} /><h3>Jobs</h3><a className="right small" href="#/jobs">All jobs</a></div>
          <div className="card-body col" style={{ gap: 6 }}>
            {data.jobs.length === 0 && <div className="muted small">No jobs in this project since the tools last started.</div>}
            {data.jobs.map((j: any) => (
              <a key={j.id} href={`#/jobs/${j.id}`} className="row small" style={{ color: "inherit" }}>
                {j.running ? <Loader2 size={13} className="spin" color="var(--accent)" /> : <span className={`dot ${j.exit === 0 ? "ok" : "bad"}`} />}
                <span className="mono">{j.tool}</span>
                <span className="muted ellipsis grow">{j.command}</span>
                <span className="faint nowrap">{j.running ? `${j.seconds}s` : ago(j.ended)}</span>
              </a>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><h3>Where things stand</h3></div>
          <div className="card-body col" style={{ gap: 10 }}>
            {data.notes.length === 0 && <div className="muted small">No notes yet. Chats leave a note here when they stop.</div>}
            {data.notes.map((n: any) => (
              <div key={n.id} className="small">
                <div className="faint tiny">{fmtTime(n.created)} · {n.source}</div>
                <div>{n.text}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="grid g2 mt">
        <div className="card">
          <div className="card-head"><h3>Most serious open findings</h3><a className="right small" href="#/findings">All findings</a></div>
          {data.top_findings.length === 0 ? (
            <Empty title="No findings yet">Findings appear here as the models and tools record them.</Empty>
          ) : (
            <table className="t">
              <tbody>
                {data.top_findings.map((f: any) => (
                  <tr key={f.id} className="click" onClick={() => (location.hash = `#/findings/${f.id}`)}>
                    <td style={{ width: 90 }}><Sev s={f.severity} /></td>
                    <td><div>{f.title}</div><div className="muted tiny mono">{f.address}{f.port ? `:${f.port}/${f.protocol}` : ""}</div></td>
                    <td style={{ width: 100 }}><Status s={f.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h3>Recent activity</h3><a className="right small" href="#/timeline">Timeline</a></div>
          <div className="card-body col" style={{ gap: 2 }}>
            {data.timeline.length === 0 && <div className="muted small">Nothing yet.</div>}
            {data.timeline.map((i: any) => (
              <div key={i.ref} className="row small" style={{ alignItems: "flex-start" }}>
                <span className="mono faint nowrap" style={{ width: 70 }}>{fmtTime(i.ts, false)}</span>
                <span className={`tl-src ${i.source}`} style={{ width: 62 }}>{i.source}</span>
                <span className="grow" style={{ minWidth: 0 }}>{i.summary}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
