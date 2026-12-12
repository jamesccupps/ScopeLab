import { useState } from "react";
import { Loader2, Square, TerminalSquare } from "lucide-react";
import { api, ago, fmtTime } from "../api";
import { Drawer, Empty, ErrorLine, PageHead, useData, useToast } from "../ui";

function JobDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const toast = useToast();
  const { data, reload } = useData(() => api(`/jobs/${id}`), [id], 3000);
  if (!data) return <Drawer title="Loading..." onClose={onClose}><div className="muted">Loading...</div></Drawer>;
  if (data.error) return <Drawer title={`Job ${id}`} onClose={onClose}><div className="callout bad">{data.error}</div></Drawer>;
  const cancel = async () => {
    try { await api(`/jobs/${id}/cancel`, { body: {} }); toast("Job stopped"); reload(); } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <Drawer title={<span className="row">{data.running ? <Loader2 size={15} className="spin" color="var(--accent)" /> : <span className={`dot ${data.exit === 0 ? "ok" : "bad"}`} />} {data.tool} <span className="mono muted small">{data.id}</span></span>}
      sub={`${data.client} · started ${fmtTime(data.started)} · ${data.running ? `${data.seconds} s so far` : `exit ${data.exit} after ${data.seconds} s`}`}
      onClose={onClose}
      actions={data.running && <button className="btn danger" onClick={cancel}><Square size={13} /> Stop</button>}>
      <div className="kv">
        <div>Command</div><div className="mono small">{data.command}</div>
        <div>Output file</div><div className="mono small">{data.output}</div>
        {data.files?.length > 0 && (<><div>Also saved</div><div className="mono small">{data.files.join(", ")}</div></>)}
        {data.conversation && (<><div>Conversation</div><div className="mono small">{data.conversation}</div></>)}
        {data.note && (<><div>Note</div><div>{data.note}</div></>)}
      </div>
      <pre className="out" style={{ maxHeight: "none" }}>{data.text}</pre>
    </Drawer>
  );
}

export default function Jobs({ arg }: { arg?: string }) {
  const [all, setAll] = useState(false);
  const [sel, setSel] = useState<string | null>(arg || null);
  const { data, error } = useData(() => api(`/jobs${all ? "?all=1" : ""}`), [all], 5000);
  const jobs = data?.jobs || [];
  return (
    <>
      <PageHead title="Jobs" sub="Every tool run in the Kali container, by any chat or by you. Full output is kept as evidence.">
        <label className="check small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> all projects</label>
      </PageHead>
      <ErrorLine error={error || data?.error} />
      <div className="card">
        {jobs.length === 0 ? (
          <Empty icon={<TerminalSquare size={22} className="muted" />} title="No jobs since the tools last started">Older runs are in the Timeline and their output under Files.</Empty>
        ) : (
          <table className="t">
            <thead><tr><th /><th>Tool</th><th>Where</th><th>Command</th><th>By</th><th>Started (UTC)</th><th>Took</th></tr></thead>
            <tbody>
              {jobs.map((j: any) => (
                <tr key={j.id} className={`click ${sel === j.id ? "sel" : ""}`} onClick={() => setSel(j.id)}>
                  <td style={{ width: 28 }}>{j.running ? <Loader2 size={14} className="spin" color="var(--accent)" /> : <span className={`dot ${j.exit === 0 ? "ok" : "bad"}`} title={`exit ${j.exit}`} />}</td>
                  <td className="mono">{j.tool}</td>
                  <td className="small nowrap">{j.worker && j.worker !== "pc" ? <span className="badge">{j.worker} worker</span> : <span className="muted">PC</span>}</td>
                  <td className="mono small ellipsis" style={{ maxWidth: 520 }}>{j.command}</td>
                  <td className="small muted">{j.client}</td>
                  <td className="mono small nowrap">{fmtTime(j.started)}</td>
                  <td className="small nowrap">{j.running ? `${j.seconds}s...` : `${j.seconds}s`}<div className="tiny faint">{j.ended ? ago(j.ended) : ""}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {sel && <JobDrawer id={sel} onClose={() => setSel(null)} />}
    </>
  );
}
