import { useEffect, useState } from "react";
import { Server } from "lucide-react";
import { api, fmtTime, SEVERITIES } from "../api";
import { Drawer, Empty, ErrorLine, PageHead, Sev, Status, useData, useToast } from "../ui";
import { NoteBox } from "./Findings";

function AssetDrawer({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const { data, reload } = useData(() => api(`/assets/${id}`), [id]);
  const [edit, setEdit] = useState<any>({});
  useEffect(() => { if (data) setEdit({ ...data.asset }); }, [data]);
  if (!data) return <Drawer title="Loading..." onClose={onClose}><div className="muted">Loading...</div></Drawer>;
  const a = data.asset;
  const changed = ["name", "kind", "tags", "notes"].filter((k) => (edit[k] ?? "") !== (a[k] ?? ""));
  const save = async () => {
    try {
      await api(`/assets/${id}/update`, { body: Object.fromEntries(changed.map((k) => [k, edit[k] ?? ""])) });
      toast("Asset saved");
      reload();
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <Drawer title={<span className="mono">{a.address}</span>} sub={`${a.name || "unnamed"}${a.kind ? " · " + a.kind : ""} · first seen ${fmtTime(a.created)}`} onClose={onClose}>
      <div className="grid g2">
        <div className="field"><label>Name</label><input className="input" value={edit.name || ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></div>
        <div className="field"><label>Kind</label><input className="input" value={edit.kind || ""} onChange={(e) => setEdit({ ...edit, kind: e.target.value })} placeholder="router, PLC, camera, firmware image" /></div>
        <div className="field"><label>Tags</label><input className="input" value={edit.tags || ""} onChange={(e) => setEdit({ ...edit, tags: e.target.value })} /></div>
        <div className="field"><label>Notes</label><input className="input" value={edit.notes || ""} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} /></div>
      </div>
      {changed.length > 0 && <div><button className="btn primary" onClick={save}>Save</button></div>}
      <div>
        <div className="section-title">Services ({data.services.length})</div>
        {data.services.length === 0 ? <div className="muted small">None recorded.</div> : (
          <table className="t">
            <thead><tr><th>Port</th><th>State</th><th>Service</th><th>Product / version</th></tr></thead>
            <tbody>{data.services.map((s: any) => (
              <tr key={s.id}><td className="mono">{s.port}/{s.protocol}</td><td>{s.state}</td><td>{s.name}</td><td>{s.product} <span className="muted">{s.version}</span></td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
      <div>
        <div className="section-title">Findings ({data.findings.length})</div>
        {data.findings.length === 0 ? <div className="muted small">None.</div> : (
          <table className="t"><tbody>{data.findings.map((f: any) => (
            <tr key={f.id} className="click" onClick={() => (location.hash = `#/findings/${f.id}`)}>
              <td style={{ width: 90 }}><Sev s={f.severity} /></td><td>{f.title}</td><td style={{ width: 110 }}><Status s={f.status} /></td>
            </tr>
          ))}</tbody></table>
        )}
      </div>
      <div>
        <div className="section-title">Notes</div>
        <div className="col" style={{ gap: 8 }}>
          {data.notes.map((n: any) => <div key={n.id} className="small"><span className="faint mono tiny">{fmtTime(n.created)} · {n.source}</span><div>{n.text}</div></div>)}
          <NoteBox address={a.address} onSaved={reload} />
        </div>
      </div>
    </Drawer>
  );
}

export default function Assets() {
  const { data, error, reload } = useData(() => api("/assets"), [], 20000);
  const [sel, setSel] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const list = (data?.assets || []).filter((a: any) => !q || `${a.address} ${a.name} ${a.kind} ${a.tags}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <PageHead title="Assets" sub="Hosts, devices, apps and images in this project, with what's known about each.">
        <input className="input" style={{ width: 260 }} placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} />
      </PageHead>
      <ErrorLine error={error} />
      <div className="card">
        {list.length === 0 ? (
          <Empty icon={<Server size={22} className="muted" />} title="No assets yet">Scans imported into the project and findings with an address add them.</Empty>
        ) : (
          <table className="t">
            <thead><tr><th>Address</th><th>Name</th><th>Kind</th><th>Services</th><th>Open findings</th><th>Worst</th><th>Updated</th></tr></thead>
            <tbody>
              {list.map((a: any) => (
                <tr key={a.id} className={`click ${sel === a.id ? "sel" : ""}`} onClick={() => setSel(a.id)}>
                  <td className="mono">{a.address}</td><td>{a.name}</td><td className="muted">{a.kind}</td>
                  <td>{a.services}</td><td>{a.open_findings}</td>
                  <td>{a.worst != null ? <Sev s={SEVERITIES[a.worst]} /> : <span className="faint">-</span>}</td>
                  <td className="mono tiny muted">{fmtTime(a.updated)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {sel && <AssetDrawer id={sel} onClose={() => setSel(null)} onChanged={reload} />}
    </>
  );
}
