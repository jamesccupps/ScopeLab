import { useEffect, useRef, useState } from "react";
import { Download, FileSearch, FolderOpen, Network, RefreshCw, ShieldCheck, ShieldAlert, Upload } from "lucide-react";
import { api, fmtBytes, fmtTime, pcPath } from "../api";
import { CopyBtn, Drawer, Empty, ErrorLine, Hash, PageHead, useData, useToast } from "../ui";

const SOURCES = ["all", "upload", "tool", "report", "handoff", "sample"];
const PCAP = /\.(pcap|pcapng|cap)$/i;

function FileDrawer({ file, onClose, onChanged }: { file: any; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const [mode, setMode] = useState<"text" | "hex">("text");
  const [offset, setOffset] = useState(0);
  const [preview, setPreview] = useState<any>(null);
  const [analysis, setAnalysis] = useState<string>("");
  const [busy, setBusy] = useState("");
  const [view, setView] = useState("overview");
  const [filter, setFilter] = useState("");
  useEffect(() => {
    api(`/files/${file.id}/content?mode=${mode}&offset=${offset}`).then(setPreview).catch((e) => setPreview({ text: e.message }));
  }, [file.id, mode, offset]);
  useEffect(() => {
    if (preview?.binary && mode === "text") setMode("hex");
  }, [preview, mode]);
  const verify = async () => {
    setBusy("verify");
    try {
      const r = await api(`/files/${file.id}/verify`, { body: {} });
      toast(r.ok ? "Hash matches the record." : "The file changed or is missing since it was recorded.", r.ok ? "ok" : "error");
      onChanged();
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };
  const analyze = async (kind: string) => {
    setBusy(kind);
    setAnalysis("");
    try {
      const r = await api(`/files/${file.id}/analyze`, { body: { kind, view, filter } });
      setAnalysis(r.text);
    } catch (e: any) { setAnalysis(e.message); } finally { setBusy(""); }
  };
  return (
    <Drawer title={file.name} sub={<span className="mono">{pcPath(file.path)}</span>} onClose={onClose}
      actions={<a className="btn" href={`/api/files/${file.id}/content?mode=download`}><Download size={14} /> Download</a>}>
      <div className="kv">
        <div>Source</div><div><span className="pill">{file.source}</span> {file.added_by && <span className="muted small">by {file.added_by}</span>}</div>
        <div>Recorded</div><div className="mono">{fmtTime(file.added)}</div>
        <div>Size</div><div>{fmtBytes(file.size)} <span className="muted mono small">({file.size} bytes)</span></div>
        <div>SHA-256</div><div className="row mono small" style={{ wordBreak: "break-all" }}>{file.sha256} <CopyBtn text={file.sha256} /></div>
        <div>MD5</div><div className="mono small">{file.md5}</div>
        <div>Integrity</div>
        <div className="row">
          {file.verified_ok ? <span className="pill ok"><ShieldCheck size={12} /> matches</span> : <span className="pill bad"><ShieldAlert size={12} /> changed or missing</span>}
          <span className="muted small">checked {fmtTime(file.verified)}</span>
          <button className="btn sm" disabled={!!busy} onClick={verify}><RefreshCw size={12} className={busy === "verify" ? "spin" : ""} /> Re-hash now</button>
        </div>
        {file.note && (<><div>Note</div><div>{file.note}</div></>)}
      </div>

      <div className="card">
        <div className="card-head"><h3>Analyze</h3><span className="muted small">offline, in the Kali container; the full output is saved as evidence</span></div>
        <div className="card-body col">
          <div className="row wrap">
            <button className="btn" disabled={!!busy} onClick={() => analyze("triage")}><FileSearch size={14} /> {busy === "triage" ? "Running..." : "File triage"}</button>
            {PCAP.test(file.name) && (
              <>
                <select className="select" style={{ width: 150 }} value={view} onChange={(e) => setView(e.target.value)}>
                  {["overview", "conversations", "protocols", "endpoints", "dns", "http", "tls", "packets"].map((v) => <option key={v}>{v}</option>)}
                </select>
                <input className="input mono" style={{ width: 230 }} placeholder="Wireshark filter (optional)" value={filter} onChange={(e) => setFilter(e.target.value)} />
                <button className="btn" disabled={!!busy} onClick={() => analyze("pcap")}><Network size={14} /> {busy === "pcap" ? "Running..." : "Analyze capture"}</button>
              </>
            )}
          </div>
          {analysis && <pre className="out">{analysis}</pre>}
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h3>Contents</h3>
          <div className="seg right">
            <button className={mode === "text" ? "on" : ""} onClick={() => { setMode("text"); setOffset(0); }} disabled={preview?.binary}>Text</button>
            <button className={mode === "hex" ? "on" : ""} onClick={() => setMode("hex")}>Hex</button>
          </div>
          {mode === "hex" && (
            <div className="row">
              <button className="btn sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 4096))}>Prev</button>
              <span className="mono tiny muted">0x{offset.toString(16)}</span>
              <button className="btn sm" disabled={preview && offset + 4096 >= preview.size} onClick={() => setOffset(offset + 4096)}>Next</button>
            </div>
          )}
        </div>
        <div className="card-body">
          {!preview ? <div className="muted">Loading...</div> : <pre className="out">{preview.text || "(empty)"}</pre>}
          {preview?.truncated && mode === "text" && <div className="muted tiny mt">Showing the first 512 KB. Download for the rest.</div>}
        </div>
      </div>
    </Drawer>
  );
}

export default function Files() {
  const toast = useToast();
  const [source, setSource] = useState("all");
  const [sel, setSel] = useState<any>(null);
  const [over, setOver] = useState(false);
  const [note, setNote] = useState("");
  const [uploading, setUploading] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const { data, error, reload } = useData(() => api("/files"), [], 20000);
  const files = (data?.files || []).filter((f: any) => source === "all" || f.source === source);

  const upload = async (list: FileList | null) => {
    if (!list || !list.length) return;
    const form = new FormData();
    Array.from(list).forEach((f) => form.append("file", f, f.name));
    form.append("note", note);
    setUploading(true);
    try {
      const r = await api("/files/upload", { form });
      toast(`Added ${r.files.length} file${r.files.length === 1 ? "" : "s"}, hashed and recorded.`);
      setNote("");
      reload();
    } catch (e: any) {
      toast(e.message, "error");
    } finally {
      setUploading(false);
    }
  };

  return (
    <>
      <PageHead title="Files & evidence" sub="Everything you add and everything the tools produce, with SHA-256 recorded on arrival." />
      <ErrorLine error={error} />
      <div
        className={`dropzone ${over ? "over" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}
      >
        <Upload size={20} />
        <div style={{ marginTop: 6 }}>{uploading ? "Uploading and hashing..." : "Drop captures, binaries, firmware, logs or documents here, or click to choose"}</div>
        <div className="tiny faint">Saved to {pcPath("samples/<project>")}, never run, only analyzed</div>
        <input ref={input} type="file" multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
      </div>
      <div className="row mt">
        <input className="input" style={{ maxWidth: 420 }} placeholder="Note for the next upload (where it came from, how it was captured)" value={note} onChange={(e) => setNote(e.target.value)} />
        <div className="chips right">
          {SOURCES.map((s) => <button key={s} className={`chip ${source === s ? "on" : ""}`} onClick={() => setSource(s)}>{s}</button>)}
        </div>
      </div>
      <div className="card mt">
        {files.length === 0 ? (
          <Empty icon={<FolderOpen size={22} className="muted" />} title="No files here yet" />
        ) : (
          <div className="table-wrap">
            <table className="t">
              <thead><tr><th>Name</th><th>Source</th><th>Size</th><th>SHA-256</th><th>Recorded (UTC)</th><th>Integrity</th></tr></thead>
              <tbody>
                {files.map((f: any) => (
                  <tr key={f.id} className={`click ${sel?.id === f.id ? "sel" : ""}`} onClick={() => setSel(f)}>
                    <td><div>{f.name}</div><div className="tiny faint mono ellipsis" style={{ maxWidth: 380 }}>{f.path}</div></td>
                    <td><span className="pill">{f.source}</span></td>
                    <td className="nowrap">{fmtBytes(f.size)}</td>
                    <td><Hash value={f.sha256} /></td>
                    <td className="mono small nowrap">{fmtTime(f.added)}</td>
                    <td>{f.verified_ok ? <ShieldCheck size={15} color="var(--ok)" /> : <ShieldAlert size={15} color="var(--bad)" />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {sel && <FileDrawer file={(data?.files || []).find((f: any) => f.id === sel.id) || sel} onClose={() => setSel(null)} onChanged={async () => { await reload(); }} />}
    </>
  );
}
