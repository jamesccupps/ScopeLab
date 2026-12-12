import { useEffect, useState } from "react";
import { CheckCircle2, Cpu, Download, ExternalLink, HardDrive, Loader2, Trash2 } from "lucide-react";
import { api } from "../api";
import { ErrorLine, Modal, PageHead, useData, useToast } from "../ui";

const FIT: Record<string, { label: string; cls: string; hint: string }> = {
  fits: { label: "fits your graphics card", cls: "ok", hint: "Runs fully on the graphics card: fast." },
  partly: { label: "partly in memory", cls: "warn", hint: "Part of it sits in normal memory: slower, but fine for mixture-of-experts models." },
  slow: { label: "slow here", cls: "warn", hint: "Mostly runs on the processor: works, but slowly." },
  "too big": { label: "too big for this PC", cls: "bad", hint: "Needs more memory than this computer has." },
  unknown: { label: "fit unknown", cls: "", hint: "The installer's hardware check hasn't run (state/hardware.json is missing)." },
};

function FitPill({ fit }: { fit: string }) {
  const f = FIT[fit] || FIT.unknown;
  return <span className={`pill ${f.cls}`} title={f.hint}>{f.label}</span>;
}

function PullButton({ m, onStart }: { m: any; onStart: (name: string) => void }) {
  const p = m.pull;
  if (m.installed) return <span className="pill ok"><CheckCircle2 size={12} /> downloaded</span>;
  if (p && !p.done) {
    return (
      <div className="col" style={{ gap: 4, minWidth: 170 }}>
        <div className="row tiny"><Loader2 size={12} className="spin" /> {p.percent != null ? `${p.percent}%` : p.status}
          {p.total_gb ? <span className="faint">{p.completed_gb} of {p.total_gb} GB</span> : null}</div>
        <div className="progress"><div style={{ width: `${p.percent || 0}%` }} /></div>
      </div>
    );
  }
  return (
    <div className="col" style={{ gap: 4, alignItems: "flex-end" }}>
      <button className="btn" onClick={() => onStart(m.ollama)} disabled={m.fit === "too big"}>
        <Download size={14} /> Download ({m.size_gb.toFixed(1)} GB)
      </button>
      {p?.error && <div className="tiny" style={{ color: "var(--bad)", maxWidth: 260 }}>{p.error}</div>}
    </div>
  );
}

export default function Models() {
  const toast = useToast();
  const [busyPoll, setBusyPoll] = useState(false);
  // Poll quickly while something downloads (the hook re-runs when busyPoll changes), slowly otherwise.
  const { data, error, reload } = useData(() => api("/models/local"), [busyPoll], busyPoll ? 1500 : 15000);
  const [other, setOther] = useState("");
  const [del, setDel] = useState<string | null>(null);
  const pulling = !!data && Object.values(data.pulls || {}).some((p: any) => p && !p.done);
  useEffect(() => { if (data) setBusyPoll(pulling); }, [pulling, data]);

  const start = async (name: string) => {
    try {
      await api("/models/pull", { body: { model: name } });
      toast(`Downloading ${name}: it carries on if you leave this page.`);
      setBusyPoll(true);
      reload();
    } catch (e: any) {
      toast(e.message, "error");
    }
  };
  const remove = async (name: string) => {
    try {
      await api("/models/delete", { body: { model: name } });
      toast(`Deleted ${name}.`);
      reload();
    } catch (e: any) {
      toast(e.message, "error");
    } finally {
      setDel(null);
    }
  };

  if (!data) return <>{error ? <ErrorLine error={error} /> : <div className="muted">Loading...</div>}</>;
  const hw = data.hardware;
  const gpu = hw?.gpus?.find((g: any) => !g.integrated);
  const o = data.ollama;
  return (
    <>
      <PageHead title="Local models" sub="Models that run on this computer through Ollama: private, free, no account. Picked for this computer's graphics card." />
      <ErrorLine error={error} />

      <div className="grid g2">
        <div className="card">
          <div className="card-head"><Cpu size={15} /><h3>This computer</h3></div>
          <div className="card-body col small">
            {hw ? (
              <>
                <div>{gpu ? <><b>{gpu.name}</b>, {gpu.vram_gb} GB graphics memory</> : <b>No graphics card for models</b>}</div>
                <div className="muted">{hw.ram_gb} GB memory · {hw.cpu?.name} · {hw.disk_free_gb ?? "?"} GB free disk</div>
                <div>Picked for: <b>{data.tier.label}</b></div>
                {data.tier.note && <div className="callout small">{data.tier.note}</div>}
              </>
            ) : (
              <div className="callout warn small">The installer's hardware check hasn't run, so sizes can't be matched to this computer. Run the installer again (it keeps everything) or see docs/models.md.</div>
            )}
          </div>
        </div>
        <div className="card">
          <div className="card-head"><HardDrive size={15} /><h3>Ollama</h3></div>
          <div className="card-body col small">
            {o.reachable ? (
              <div className="row"><CheckCircle2 size={14} color="var(--ok)" /> Running (version {o.version}), {o.models.length} model{o.models.length === 1 ? "" : "s"} downloaded</div>
            ) : (
              <div className="callout bad small">
                Ollama isn't answering at <span className="mono">{o.url}</span>.{" "}
                {o.in_container ? "Start the lab again (scopelab start) or check: docker compose logs ollama." :
                  "Start Ollama from the Start menu (or run \"ollama serve\"), then reload this page. Not installed? Run the ScopeLab installer again and tick Ollama."}
              </div>
            )}
            <div className="muted">Downloads go into Ollama's own folder. Chats pick them under "Local (Ollama)". Cloud models need an API key instead: <a href="#/settings">Models & keys</a>.</div>
          </div>
        </div>
      </div>

      <div className="section-title mt">Recommended for this computer</div>
      <div className="grid g3">
        {data.picks.map((p: any) => (
          <div key={p.kind} className="card">
            <div className="card-head"><h3>{p.kind_label}</h3><span className="right"><FitPill fit={p.model.fit} /></span></div>
            <div className="card-body col small">
              <div><b>{p.model.name}</b> <span className="faint">· {p.model.params}</span></div>
              <div className="muted">{p.model.notes}</div>
              <div className="tiny faint">{p.about}</div>
              <div className="row tiny">
                <span className="faint">License: {p.model.license}</span>
                <a className="right" href={p.model.source} target="_blank" rel="noreferrer">Model page <ExternalLink size={11} /></a>
              </div>
              <div className="row" style={{ justifyContent: "flex-end" }}><PullButton m={p.model} onStart={start} /></div>
            </div>
          </div>
        ))}
      </div>
      <div className="callout small mt">
        <b>About unrestricted models:</b> {data.kinds.unrestricted.about}
      </div>

      <div className="section-title mt">Every model in the catalog</div>
      <div className="card">
        <div className="table-wrap">
          <table className="t">
            <thead><tr><th>Model</th><th>Kind</th><th>Size</th><th>Here</th><th></th></tr></thead>
            <tbody>
              {data.all.map((m: any) => (
                <tr key={m.id}>
                  <td><div>{m.name}</div><div className="tiny faint mono">{m.ollama}</div></td>
                  <td className="small">{data.kinds[m.kind]?.label}</td>
                  <td className="small nowrap">{m.size_gb.toFixed(1)} GB</td>
                  <td><FitPill fit={m.fit} /></td>
                  <td style={{ textAlign: "right" }}><PullButton m={m} onStart={start} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card-body tiny faint">Catalog checked on {data.catalog_date}; sizes are the download. Updates to the list come with ScopeLab updates.</div>
      </div>

      <div className="grid g2 mt">
        <div className="card">
          <div className="card-head"><h3>Downloaded in Ollama</h3></div>
          <div className="card-body col small">
            {o.models.length === 0 && <div className="muted">Nothing yet.</div>}
            {o.models.map((m: any) => (
              <div key={m.name} className="row">
                <span className="mono ellipsis grow" title={m.name}>{m.name}</span>
                <span className="faint nowrap">{m.size_gb} GB</span>
                <button className="btn" title="Delete from Ollama" onClick={() => setDel(m.name)}><Trash2 size={13} /></button>
              </div>
            ))}
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3>Another model</h3></div>
          <div className="card-body col small">
            <div className="muted">Any Ollama model name, or a GGUF on Hugging Face as <span className="mono">hf.co/&lt;user&gt;/&lt;repo&gt;:&lt;quant&gt;</span>.</div>
            <div className="row">
              <input className="input mono grow" value={other} onChange={(e) => setOther(e.target.value)} placeholder="qwen3.8:27b" />
              <button className="btn" disabled={!other.trim()} onClick={() => { start(other.trim()); setOther(""); }}><Download size={14} /> Download</button>
            </div>
            {Object.entries(data.pulls || {}).filter(([n]) => !data.all.some((m: any) => m.ollama === n)).map(([n, p]: any) => (
              <div key={n} className="tiny">
                <span className="mono">{n}</span>: {p.error ? <span style={{ color: "var(--bad)" }}>{p.error}</span> : p.done ? "downloaded" : `${p.percent ?? 0}%`}
              </div>
            ))}
          </div>
        </div>
      </div>

      {del && (
        <Modal title="Delete this model?" onClose={() => setDel(null)}
          footer={<><button className="btn" onClick={() => setDel(null)}>Keep it</button><button className="btn danger" onClick={() => remove(del)}>Delete</button></>}>
          <p className="small"><span className="mono">{del}</span> is removed from Ollama (its disk space comes back). Chats that used it keep their history; download it again any time.</p>
        </Modal>
      )}
    </>
  );
}
