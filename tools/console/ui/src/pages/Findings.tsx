import { useEffect, useState } from "react";
import { Bug, Plus, Search } from "lucide-react";
import { api, fmtTime, SEVERITIES, STATUSES } from "../api";
import { Drawer, Empty, ErrorLine, Modal, PageHead, Sev, Status, useData, useToast } from "../ui";

export function NoteBox({ findingId, address, onSaved }: { findingId?: number; address?: string; onSaved: () => void }) {
  const [text, setText] = useState("");
  const toast = useToast();
  const save = async () => {
    try {
      await api("/notes", { body: { text, finding_id: findingId || 0, address: address || "" } });
      setText("");
      onSaved();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <div className="row" style={{ alignItems: "flex-start" }}>
      <textarea className="textarea" style={{ minHeight: 54 }} placeholder="Add a note (what you checked, what's next)" value={text} onChange={(e) => setText(e.target.value)} />
      <button className="btn" disabled={!text.trim()} onClick={save}>Add</button>
    </div>
  );
}

function FindingDrawer({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const { data, reload } = useData(() => api(`/findings/${id}`), [id]);
  const [edit, setEdit] = useState<any>({});
  const [evidence, setEvidence] = useState("");
  useEffect(() => { if (data) setEdit({ ...data.finding }); }, [data]);
  if (!data) return <Drawer title="Loading..." onClose={onClose}><div className="muted">Loading...</div></Drawer>;
  const f = data.finding;
  const save = async (patch: any) => {
    try {
      const r = await api(`/findings/${id}/update`, { body: patch });
      toast(r.message);
      setEvidence("");
      reload();
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const changed = ["title", "description", "recommendation", "cve", "cvss"].filter((k) => (edit[k] ?? "") !== (f[k] ?? ""));
  return (
    <Drawer title={<span className="row"><Sev s={f.severity} /> {f.title}</span>} sub={<span className="mono">#{f.id} · {f.address || "general"}{f.port ? `:${f.port}/${f.protocol}` : ""} · {f.source}</span>} onClose={onClose}>
      <div className="row wrap">
        <div className="field" style={{ width: 160 }}><label>Severity</label>
          <select className="select" value={f.severity} onChange={(e) => save({ severity: e.target.value })}>{SEVERITIES.map((s) => <option key={s}>{s}</option>)}</select></div>
        <div className="field" style={{ width: 180 }}><label>Status</label>
          <select className="select" value={f.status} onChange={(e) => save({ status: e.target.value })}>{STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select></div>
        <div className="field" style={{ width: 160 }}><label>CVE</label><input className="input mono" value={edit.cve || ""} onChange={(e) => setEdit({ ...edit, cve: e.target.value })} /></div>
        <div className="field" style={{ width: 90 }}><label>CVSS</label><input className="input mono" value={edit.cvss ?? ""} onChange={(e) => setEdit({ ...edit, cvss: e.target.value })} /></div>
      </div>
      <div className="field"><label>Title</label><input className="input" value={edit.title || ""} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></div>
      <div className="field"><label>Description</label><textarea className="textarea" value={edit.description || ""} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></div>
      <div className="field"><label>Recommendation</label><textarea className="textarea" style={{ minHeight: 60 }} value={edit.recommendation || ""} onChange={(e) => setEdit({ ...edit, recommendation: e.target.value })} /></div>
      {changed.length > 0 && (
        <div className="row"><button className="btn primary" onClick={() => save(Object.fromEntries(changed.map((k) => [k, edit[k]])))}>Save changes</button><span className="muted small">{changed.join(", ")}</span></div>
      )}
      <div>
        <div className="section-title">Evidence</div>
        <pre className="out" style={{ maxHeight: 220 }}>{f.evidence || "(none recorded)"}</pre>
        <div className="row mt">
          <input className="input mono" placeholder="Add evidence: a file path under /workspace or an excerpt" value={evidence} onChange={(e) => setEvidence(e.target.value)} />
          <button className="btn" disabled={!evidence.trim()} onClick={() => save({ add_evidence: evidence })}>Add</button>
        </div>
      </div>
      <div>
        <div className="section-title">Notes</div>
        <div className="col" style={{ gap: 8 }}>
          {data.notes.map((n: any) => <div key={n.id} className="small"><span className="faint mono tiny">{fmtTime(n.created)} · {n.source}</span><div>{n.text}</div></div>)}
          <NoteBox findingId={f.id} onSaved={reload} />
        </div>
      </div>
      <div>
        <div className="section-title">History</div>
        <div className="col small" style={{ gap: 4 }}>
          <div className="mono tiny muted">{fmtTime(f.created)} created by {f.source}</div>
          {data.history.map((h: any) => <div key={h.id} className="mono tiny muted">{fmtTime(h.ts)} {h.client}: {h.detail}</div>)}
        </div>
      </div>
    </Drawer>
  );
}

function NewFinding({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [f, setF] = useState<any>({ severity: "medium", status: "suspected" });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    try {
      const r = await api("/findings/new", { body: f });
      toast(r.message);
      onSaved();
      onClose();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <Modal title="New finding" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!f.title} onClick={save}>Save finding</button></>}>
      <div className="field"><label>Title</label><input className="input" autoFocus value={f.title || ""} onChange={set("title")} /></div>
      <div className="row">
        <div className="field grow"><label>Severity</label><select className="select" value={f.severity} onChange={set("severity")}>{SEVERITIES.map((s) => <option key={s}>{s}</option>)}</select></div>
        <div className="field grow"><label>Status</label><select className="select" value={f.status} onChange={set("status")}>{STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select></div>
      </div>
      <div className="row">
        <div className="field grow"><label>Asset (IP, host, device)</label><input className="input mono" value={f.address || ""} onChange={set("address")} /></div>
        <div className="field" style={{ width: 100 }}><label>Port</label><input className="input mono" value={f.port || ""} onChange={set("port")} /></div>
      </div>
      <div className="field"><label>Description</label><textarea className="textarea" value={f.description || ""} onChange={set("description")} /></div>
      <div className="field"><label>Evidence</label><input className="input mono" value={f.evidence || ""} onChange={set("evidence")} placeholder="/workspace/evidence/... or an excerpt" /></div>
    </Modal>
  );
}

export default function Findings({ arg }: { arg?: string }) {
  const [severity, setSeverity] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<number | null>(arg ? Number(arg) : null);
  const [creating, setCreating] = useState(false);
  const params = new URLSearchParams({ ...(severity && { severity }), ...(status && { status }), ...(q && { q }) }).toString();
  const { data, error, reload } = useData(() => api(`/findings?${params}`), [params], 15000);
  const list = data?.findings || [];
  return (
    <>
      <PageHead title="Findings" sub="Recorded by the models, the tools and you. Suspected until verified.">
        <button className="btn primary" onClick={() => setCreating(true)}><Plus size={14} /> New finding</button>
      </PageHead>
      <ErrorLine error={error} />
      <div className="row wrap">
        <div className="chips">
          <button className={`chip ${!severity ? "on" : ""}`} onClick={() => setSeverity("")}>all</button>
          {SEVERITIES.map((s) => <button key={s} className={`chip ${severity === s ? "on" : ""}`} onClick={() => setSeverity(s)}>{s}</button>)}
        </div>
        <select className="select" style={{ width: 170 }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">any status</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
        </select>
        <div className="row right" style={{ width: 300 }}><Search size={14} className="muted" /><input className="input" placeholder="Search title, CVE, asset" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      </div>
      <div className="card mt">
        {list.length === 0 ? (
          <Empty icon={<Bug size={22} className="muted" />} title="No findings match" />
        ) : (
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Severity</th><th>Finding</th><th>Asset</th><th>Status</th><th>CVE</th><th>Source</th><th>Updated</th></tr></thead>
              <tbody>
                {list.map((f: any) => (
                  <tr key={f.id} className={`click ${sel === f.id ? "sel" : ""}`} onClick={() => setSel(f.id)}>
                    <td style={{ width: 96 }}><Sev s={f.severity} /></td>
                    <td><div>{f.title}</div><div className="tiny faint mono">#{f.id}</div></td>
                    <td className="mono small nowrap">{f.address || "-"}{f.port ? `:${f.port}/${f.protocol}` : ""}</td>
                    <td><Status s={f.status} /></td>
                    <td className="mono small">{f.cve || ""}</td>
                    <td className="small muted">{f.source}</td>
                    <td className="mono tiny muted nowrap">{fmtTime(f.updated)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {sel && <FindingDrawer id={sel} onClose={() => { setSel(null); if (location.hash.split("/").length > 2) location.hash = "#/findings"; }} onChanged={reload} />}
      {creating && <NewFinding onClose={() => setCreating(false)} onSaved={reload} />}
    </>
  );
}
