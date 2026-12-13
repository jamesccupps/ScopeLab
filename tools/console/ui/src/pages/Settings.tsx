import { useEffect, useState } from "react";
import { CheckCircle2, ExternalLink, KeyRound, RefreshCw, Trash2 } from "lucide-react";
import { api, fmtTime, pcPath, site } from "../api";
import { ErrorLine, PageHead, useData, useToast } from "../ui";

function ProviderCard({ p, onChanged }: { p: any; onChanged: () => void }) {
  const toast = useToast();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState("");
  const [test, setTest] = useState<string>("");
  const save = async () => {
    setBusy("save");
    try {
      const r = await api(`/providers/${p.id}/key`, { body: { key } });
      toast(`${p.label} key saved (ends ${r.last4})`);
      setKey("");
      onChanged();
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(""); }
  };
  const remove = async () => {
    if (!window.confirm(`Remove the saved ${p.label} key?`)) return;
    await api(`/providers/${p.id}/key/delete`, { body: {} });
    toast(`${p.label} key removed`);
    onChanged();
  };
  const check = async () => {
    setBusy("test");
    setTest("");
    try {
      const r = await api(`/models?provider=${p.id}&refresh=1`);
      setTest(r.error ? `Problem: ${r.error}` : `Works: ${r.models.length} models available`);
    } catch (e: any) { setTest(`Problem: ${e.message}`); } finally { setBusy(""); }
  };
  return (
    <div className="card">
      <div className="card-head">
        <KeyRound size={15} className="muted" />
        <h3>{p.label}</h3>
        <span className="right">
          {p.local ? <span className="pill accent">local, no key</span> : p.has_key ? <span className="pill ok"><CheckCircle2 size={12} /> key ends {p.last4}</span> : <span className="pill">no key</span>}
        </span>
      </div>
      <div className="card-body col">
        {p.local ? (
          <div className="small muted">{p.id === "ollama" ? "Uses Ollama on this PC (port 11434). Ollama has to be running."
            : p.id === "llamacpp" ? "Uses llama.cpp's own server (llama-server) on this PC (port 8080), for models Ollama and Jan can't run yet. Start it with the model you want; it serves that one model (docs/models.md)."
            : "Uses Jan's Local API Server on this PC (port 1337). Jan has to be running for these models to answer."}</div>
        ) : (
          <div className="row">
            <input className="input mono" type="password" autoComplete="off" placeholder={p.has_key ? "Paste a new key to replace it" : "Paste the API key"} value={key} onChange={(e) => setKey(e.target.value)} />
            <button className="btn primary" disabled={!key.trim() || !!busy} onClick={save}>Save</button>
          </div>
        )}
        <div className="row small">
          <button className="btn sm" disabled={!!busy || (!p.has_key && !p.local)} onClick={check}><RefreshCw size={12} className={busy === "test" ? "spin" : ""} /> Test</button>
          {p.has_key && <button className="btn ghost sm" onClick={remove}><Trash2 size={12} /> Remove</button>}
          {p.key_url && <a className="btn ghost sm" href={p.key_url} target="_blank" rel="noreferrer"><ExternalLink size={12} /> Get a key</a>}
          {p.updated && <span className="faint tiny right">saved {fmtTime(p.updated)}</span>}
        </div>
        {test && <div className={`callout small ${test.startsWith("Works") ? "ok" : "bad"}`}>{test}</div>}
      </div>
    </div>
  );
}

export default function Settings() {
  const { data, error, reload } = useData(() => api("/providers"), []);
  return (
    <>
      <PageHead title="Models & keys" sub="API keys for the console's chat. Stored encrypted; the browser never gets them back, only the last four characters." />
      <ErrorLine error={error} />
      <div className="callout small" style={{ marginBottom: 14 }}>
        Keys are encrypted with a secret kept in <span className="mono">{pcPath(".env", "")}</span> (SCOPELAB_CONSOLE_KEY), separate from the database.
        {site.profiles.includes("librechat") && " LibreChat keeps its own copies; entering a key here doesn't change LibreChat."}
      </div>
      <div className="grid g3">
        {(data?.providers || []).map((p: any) => <ProviderCard key={p.id} p={p} onChanged={reload} />)}
      </div>
      {site.profiles.includes("agents") && <AgentsCard a={data?.agents} onChanged={reload} />}
      <VendorCard />
    </>
  );
}

/** Secrets for vendor client use (your own account at a vendor): models write {{secret:NAME}}; the console fills
 * the value in only for requests to the domain it's tied to, and blanks it out of replies. */
function VendorCard() {
  const toast = useToast();
  const [list, setList] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("");
  const [value, setValue] = useState("");
  const load = async () => { try { setList((await api("/vendor-secrets")).secrets || []); } catch { /* offline */ } };
  useEffect(() => { load(); }, []);
  const save = async () => {
    try {
      const r = await api("/vendor-secrets/set", { body: { name, domain, value } });
      toast(`Saved ${r.name} for ${r.domain} (ends ${r.last4})`);
      setName(""); setDomain(""); setValue("");
      load();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const remove = async (n: string) => {
    if (!window.confirm(`Remove the vendor secret ${n}?`)) return;
    try { await api("/vendor-secrets/delete", { body: { name: n } }); load(); } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <div className="card" style={{ marginTop: 14 }}>
      <div className="card-head"><KeyRound size={15} className="muted" /><h3>Vendor accounts</h3>
        <span className="muted small">for using your own account at a vendor you approved (vendor_request)</span></div>
      <div className="card-body col small" style={{ gap: 8 }}>
        <div className="muted">Models write <span className="mono">{"{{secret:NAME}}"}</span>; the console fills the value in only for requests to the
          domain you tie it to, and blanks it out of replies, so models never see it. Each vendor host still needs your approval (Targets, Temporary).</div>
        {list.length === 0 && <div className="muted">No vendor secrets saved.</div>}
        {list.map((v) => (
          <div key={v.name} className="row" style={{ gap: 8 }}>
            <span className="mono">{v.name}</span><span className="muted">for {v.domain}</span>
            {v.last4 && <span className="muted">ends {v.last4}</span>}
            <button className="btn ghost sm right" onClick={() => remove(v.name)}><Trash2 size={12} /> Remove</button>
          </div>
        ))}
        <div className="row wrap" style={{ gap: 6 }}>
          <input className="input mono" style={{ width: 170 }} placeholder="name, e.g. kasa_password" value={name} onChange={(e) => setName(e.target.value)} />
          <input className="input mono" style={{ width: 200 }} placeholder="domain, e.g. tplinkcloud.com" value={domain} onChange={(e) => setDomain(e.target.value)} />
          <input className="input mono" style={{ width: 200 }} type="password" autoComplete="off" placeholder="the secret" value={value} onChange={(e) => setValue(e.target.value)} />
          <button className="btn primary sm" disabled={!name.trim() || !domain.trim() || !value} onClick={save}>Save</button>
        </div>
      </div>
    </div>
  );
}

function AgentsCard({ a, onChanged }: { a: any; onChanged: () => void }) {
  const toast = useToast();
  const [tok, setTok] = useState("");
  if (!a) return null;
  const k = (a.keys || []).find((x: any) => x.id === "claude-code") || {};
  const save = async () => {
    try {
      const r = await api(`/providers/claude-code/key`, { body: { key: tok } });
      toast(`Claude Code sign-in saved (ends ${r.last4})`);
      setTok("");
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const remove = async () => {
    if (!window.confirm("Remove the saved Claude Code sign-in token?")) return;
    await api(`/providers/claude-code/key/delete`, { body: {} });
    onChanged();
  };
  const claudeVia = k.has_key ? "your Claude subscription (token below)" : a.has_anthropic_key ? "your Anthropic API key (above)" : "nothing yet: add a token below or an Anthropic key above";
  const geminiVia = a.has_google_key ? "your Gemini API key (Google Gemini, above)" : "nothing yet: add a Gemini API key above (Google Gemini)";
  const agyVia = a.antigravity_signed_in ? "your Google account (Antigravity plan quota)" : a.has_google_key ? "your Gemini API key (until you sign in below)" : "nothing yet: sign in once (below)";
  return (
    <div className="card" style={{ marginTop: 14 }}>
      <div className="card-head"><KeyRound size={15} className="muted" /><h3>Agents: Claude Code, Antigravity CLI and Gemini CLI</h3>
        <span className="right">{a.running ? <span className="pill ok"><CheckCircle2 size={12} /> container running</span> : <span className="pill bad">container not running</span>}</span>
      </div>
      <div className="card-body col small">
        <div className="muted">The lead model in a chat can hand sub-tasks to these agents (chip "Helpers"). They run in a locked container: their own
          shells reach only the lab's tools, and the internet only for their model's API.</div>
        <div className="kv">
          <div>Claude Code</div><div>{a.claude_code || "-"} · signs in with {claudeVia}</div>
          <div>Antigravity CLI</div><div>{a.antigravity || "-"} · signs in with {agyVia}</div>
          <div>Gemini CLI</div><div>{a.gemini_cli || "-"} · signs in with {geminiVia}</div>
        </div>
        <div className="field"><label>Claude Code sign-in token (optional, uses your Claude plan instead of API credits)</label>
          <div className="row">
            <input className="input mono" type="password" autoComplete="off" placeholder={k.has_key ? `Saved (ends ${k.last4}); paste a new one to replace it` : "Paste the token from claude-token.sh"} value={tok} onChange={(e) => setTok(e.target.value)} />
            <button className="btn primary" disabled={!tok.trim()} onClick={save}>Save</button>
            {k.has_key && <button className="btn ghost sm" onClick={remove}><Trash2 size={12} /> Remove</button>}
          </div>
          <div className="tiny muted mt">In a terminal on this PC: <span className="mono">docker exec -it -u agent scopelab-agents /opt/agents/claude-token.sh</span>, open the link,
            sign in with your Claude account, paste the code back, then paste the token it prints here.</div>
        </div>
        <div className="tiny muted">Antigravity CLI with your Google account (free accounts get a weekly quota): in a terminal on this PC run
          <span className="mono"> docker exec -it -u agent scopelab-agents /opt/agents/agy-login.sh</span>, pick the Google sign-in, open the link,
          sign in, paste the code back, then type /quit.</div>
        <div className="tiny muted">Gemini CLI needs a Gemini API key: Google stopped it for personal Google sign-ins (free, AI Pro and Ultra)
          on June 18, 2026.</div>
      </div>
    </div>
  );
}
