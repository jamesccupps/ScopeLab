import { useState } from "react";
import { Link2, Link2Off, RefreshCw } from "lucide-react";
import { api, fmtTime } from "../api";
import { ErrorLine, PageHead, useData } from "../ui";

const SOURCES = [
  { id: "tools", label: "Tools (audit log)" },
  { id: "console", label: "Console (you)" },
  { id: "findings", label: "Findings store" },
];

export default function Timeline() {
  const [sources, setSources] = useState<string[]>(["tools", "console", "findings"]);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const { data, error } = useData(() => api(`/timeline?sources=${sources.join(",")}&limit=800`), [sources.join(",")], 15000);
  const verify = useData(() => api("/audit/verify"), []);
  const items = (data?.items || []).filter((i: any) => !q || `${i.summary} ${i.actor} ${i.kind}`.toLowerCase().includes(q.toLowerCase()));
  const days: Record<string, any[]> = {};
  for (const i of items) (days[(i.ts || "").slice(0, 10)] ||= []).push(i);
  const v = verify.data;
  return (
    <>
      <PageHead title="Timeline" sub="Everything that happened in this project, newest first, in UTC." />
      <ErrorLine error={error} />
      <div className={`callout ${v?.ok ? "ok" : v ? "bad" : ""} row small`}>
        {v?.ok ? <Link2 size={15} color="var(--ok)" /> : <Link2Off size={15} color="var(--bad)" />}
        {!v ? "Checking the audit log..." : v.error ? `Audit log not reachable: ${v.error}` : v.ok
          ? <span>Audit log intact: {v.chained} entries hash-chained{v.unchained_before_chain ? `, ${v.unchained_before_chain} earlier entries from before chaining` : ""}. Any edit or removal would break the chain.</span>
          : <span><b>Audit log chain broken</b> at entry {v.broken_at}: {v.reason}.</span>}
        <button className="btn sm right" onClick={() => verify.reload()}><RefreshCw size={12} /> Verify now</button>
      </div>
      <div className="row mt wrap">
        <div className="chips">
          {SOURCES.map((s) => (
            <button key={s.id} className={`chip ${sources.includes(s.id) ? "on" : ""}`}
              onClick={() => setSources(sources.includes(s.id) ? sources.filter((x) => x !== s.id) : [...sources, s.id])}>{s.label}</button>
          ))}
        </div>
        <input className="input right" style={{ width: 300 }} placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card mt" style={{ padding: "0 12px 12px" }}>
        {items.length === 0 && <div className="empty">Nothing recorded yet.</div>}
        {Object.entries(days).map(([day, list]) => (
          <div key={day}>
            <div className="tl-day">{day}</div>
            {list.map((i: any) => (
              <div key={i.ref}>
                <div className="tl-item" onClick={() => setOpen(open === i.ref ? null : i.ref)}>
                  <span className="mono small muted">{fmtTime(i.ts, false)}</span>
                  <span><span className={`tl-src ${i.source}`}>{i.source}</span><div className="tiny faint ellipsis">{i.actor}</div></span>
                  <span style={{ minWidth: 0, wordBreak: "break-word" }}>{i.summary}</span>
                </div>
                {open === i.ref && i.detail && <pre className="out" style={{ margin: "0 10px 8px 186px" }}>{JSON.stringify(i.detail, null, 2)}</pre>}
              </div>
            ))}
          </div>
        ))}
      </div>
    </>
  );
}
