import { useEffect, useState } from "react";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { Download, FileText } from "lucide-react";
import { api, fmtTime } from "../api";
import { Empty, ErrorLine, Hash, PageHead, useData, useToast } from "../ui";

export default function Reports() {
  const toast = useToast();
  const { data, error, reload } = useData(() => api("/reports"), []);
  const [name, setName] = useState("");
  const [sel, setSel] = useState<any>(null);
  const [html, setHtml] = useState("");
  const reports = data?.reports || [];
  useEffect(() => {
    if (!sel && reports.length) setSel(reports[0]);
  }, [reports, sel]);
  useEffect(() => {
    if (!sel) return;
    api(`/files/${sel.id}/content?mode=text`).then((r) => setHtml(DOMPurify.sanitize(marked.parse(r.text || "") as string)));
  }, [sel]);
  const create = async () => {
    try {
      const r = await api("/reports/new", { body: { name } });
      toast(r.message);
      setName("");
      setSel(null);
      reload();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <>
      <PageHead title="Reports" sub="Snapshots of the project: every finding with its evidence, and every asset. Each one is hashed when written.">
        <input className="input" style={{ width: 240 }} placeholder="Report name (optional)" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn primary" onClick={create}><FileText size={14} /> Generate report</button>
      </PageHead>
      <ErrorLine error={error} />
      {reports.length === 0 ? (
        <div className="card"><Empty icon={<FileText size={22} className="muted" />} title="No reports yet">Generate one any time; it reflects the project at that moment.</Empty></div>
      ) : (
        <div className="grid" style={{ gridTemplateColumns: "300px minmax(0, 1fr)" }}>
          <div className="card" style={{ alignSelf: "start" }}>
            <table className="t"><tbody>
              {reports.map((r: any) => (
                <tr key={r.id} className={`click ${sel?.id === r.id ? "sel" : ""}`} onClick={() => setSel(r)}>
                  <td><div className="ellipsis" style={{ maxWidth: 260 }}>{r.name}</div><div className="mono tiny muted">{fmtTime(r.added)}</div></td>
                </tr>
              ))}
            </tbody></table>
          </div>
          {sel && (
            <div className="card">
              <div className="card-head">
                <h3 className="ellipsis">{sel.name}</h3>
                <span className="right row small muted">sha256 <Hash value={sel.sha256} /></span>
                <a className="btn sm" href={`/api/files/${sel.id}/content?mode=download`}><Download size={12} /> Download</a>
              </div>
              <div className="card-body md" dangerouslySetInnerHTML={{ __html: html }} />
            </div>
          )}
        </div>
      )}
    </>
  );
}
