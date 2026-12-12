import { useState } from "react";
import { ExternalLink, Send } from "lucide-react";
import { api, fmtTime } from "../api";
import { CopyBtn, Empty, ErrorLine, PageHead, useData, useToast } from "../ui";

const CHATS: Record<string, string> = {
  Gemini: "https://gemini.google.com/app",
  ChatGPT: "https://chatgpt.com/",
  Claude: "https://claude.ai/new",
  Other: "",
};

function Answer({ h, onSaved }: { h: any; onSaved: () => void }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const save = async () => {
    try {
      const r = await api(`/handoffs/${h.id}/answer`, { body: { answer: text, source: h.chat } });
      toast(r.message);
      setText("");
      onSaved();
    } catch (e: any) { toast(e.message, "error"); }
  };
  if (h.answer)
    return (
      <div>
        <div className="section-title">Answer from {h.answer_source} · {fmtTime(h.answered)}</div>
        <pre className="out" style={{ maxHeight: 260 }}>{h.answer}</pre>
      </div>
    );
  return (
    <div className="col">
      <textarea className="textarea" placeholder={`Paste ${h.chat}'s answer here`} value={text} onChange={(e) => setText(e.target.value)} />
      <div><button className="btn primary" disabled={!text.trim()} onClick={save}>Save answer to the project</button></div>
    </div>
  );
}

export default function Handoffs() {
  const toast = useToast();
  const { data, error, reload } = useData(() => api("/handoffs"), []);
  const assets = useData(() => api("/assets"), []);
  const [question, setQuestion] = useState("");
  const [background, setBackground] = useState("");
  const [chat, setChat] = useState("Gemini");
  const [addrs, setAddrs] = useState<string[]>([]);
  const create = async () => {
    try {
      await api("/handoffs/new", { body: { question, background, chat, addresses: addrs } });
      toast("Hand-off prompt written");
      setQuestion(""); setBackground(""); setAddrs([]);
      reload();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <>
      <PageHead title="Hand-offs" sub="Questions for chats that aren't connected here. Copy the prompt, paste it there, bring the answer back." />
      <ErrorLine error={error} />
      <div className="grid" style={{ gridTemplateColumns: "380px minmax(0, 1fr)" }}>
        <div className="card" style={{ alignSelf: "start" }}>
          <div className="card-head"><Send size={15} /><h3>New hand-off</h3></div>
          <div className="card-body col" style={{ gap: 12 }}>
            <div className="field"><label>For</label>
              <select className="select" value={chat} onChange={(e) => setChat(e.target.value)}>{Object.keys(CHATS).map((c) => <option key={c}>{c}</option>)}</select></div>
            <div className="field"><label>Question</label><textarea className="textarea" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Which known issues affect lighttpd 1.4.35, and which are reachable without login?" /></div>
            <div className="field"><label>Background (optional)</label><textarea className="textarea" style={{ minHeight: 60 }} value={background} onChange={(e) => setBackground(e.target.value)} /></div>
            {(assets.data?.assets || []).length > 0 && (
              <div className="field"><label>Include what's known about</label>
                <div className="chips">{assets.data.assets.map((a: any) => (
                  <button key={a.id} className={`chip ${addrs.includes(a.address) ? "on" : ""}`}
                    onClick={() => setAddrs(addrs.includes(a.address) ? addrs.filter((x) => x !== a.address) : [...addrs, a.address])}>{a.address}</button>
                ))}</div>
              </div>
            )}
            <button className="btn primary" disabled={!question.trim()} onClick={create}>Write prompt</button>
          </div>
        </div>
        <div className="col" style={{ gap: 14 }}>
          {(data?.handoffs || []).length === 0 && <div className="card"><Empty title="No hand-offs yet" /></div>}
          {(data?.handoffs || []).map((h: any) => (
            <div key={h.id} className="card">
              <div className="card-head">
                <span className="mono muted">#{h.id}</span>
                <h3 className="ellipsis grow">{h.question}</h3>
                <span className={`pill ${h.answer ? "ok" : "warn"}`}>{h.answer ? "answered" : "waiting"}</span>
              </div>
              <div className="card-body col">
                <div className="row small muted">
                  For {h.chat} · {fmtTime(h.created)}
                  <span className="right row">
                    <CopyBtn text={h.prompt} label="Copy prompt" />
                    {CHATS[h.chat] && <a className="btn sm" href={CHATS[h.chat]} target="_blank" rel="noreferrer"><ExternalLink size={12} /> Open {h.chat}</a>}
                  </span>
                </div>
                <details><summary className="small muted" style={{ cursor: "pointer" }}>Prompt</summary><pre className="out mt" style={{ maxHeight: 300 }}>{h.prompt}</pre></details>
                <Answer h={h} onSaved={reload} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
