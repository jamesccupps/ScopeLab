import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DOMPurify from "dompurify";
import { marked } from "marked";
import {
  AlertTriangle, Brain, CheckCircle2, ChevronDown, ChevronRight, Columns2, ExternalLink, FileIcon, Loader2,
  List, MessageSquarePlus, Octagon, Paperclip, Pencil, Plus, RefreshCw, Repeat2, RotateCcw, Send, Shrink, Square, TimerOff, Trash2, Upload, Users, X, XCircle,
} from "lucide-react";
import { api, fmtBytes, fmtTime, site } from "../api";
import { Empty, Modal, useData, useToast } from "../ui";
import { human, normTool, resultGist, stepSummary } from "../steps";

const SOURCES = [
  { id: "kali", label: "Kali (PC)" },
  { id: "kali-lan", label: "Kali (LAN)" },
  { id: "team", label: "Helpers" },
  { id: "findings", label: "Findings" },
  { id: "web", label: "Web" },
  { id: "ghidra", label: "Ghidra" },
  { id: "sandbox", label: "Sandbox" },
  { id: "workbench", label: "Workbench" },
  { id: "burp", label: "Burp" },
  { id: "exa", label: "Exa (paid)" },
  { id: "workspace", label: "Workspace files" },
];
const VIA = "via-helpers"; // a switch for local leads, not a source: helpers run the sources for it
const LAST = "seclab.chat.last";

function md(text: string) {
  return { __html: DOMPurify.sanitize(marked.parse(text || "", { breaks: true }) as string) };
}

/* ---------- message parts ---------- */

const fmtSecs = (s: number) => (s < 60 ? `${Math.max(0, Math.round(s))} s` : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`);

/** One tool step as one plain line: what it did, where, the gist of the result; details on a click. */
function ToolCard({ call, result, live }: { call: { id: string; name: string; args: any }; result?: any; live?: any }) {
  const [open, setOpen] = useState(false);
  const { src, tool, hidden } = normTool(call.name);
  const running = !result && live && !live.ended;
  // the model is still writing this call's input (a whole file can take minutes on a local model)
  const writing = running && !live.startedAt;
  const raw: string = (call as any).raw || live?.raw || "";
  const isError = result ? result.is_error : live?.error;
  const text: string = result?.content ?? live?.preview ?? "";
  const job = text.match(/Job ([0-9a-f]{8})/);
  const ms = result?.ms || live?.ms || (live?.ended && live?.startedAt && live?.endedAt ? live.endedAt - live.startedAt : null);
  const gist = resultGist(text, !!isError);
  const [, tick] = useState(0);
  useEffect(() => { if (!running) return; const t = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(t); }, [running]);
  if (hidden) return null;
  const waiting = !result && !live;
  return (
    <div className={`step ${running ? "running" : ""} ${isError ? "bad" : ""}`}>
      <div className="step-head" onClick={() => setOpen(!open)}>
        <span className="step-icon">{running || waiting ? <Loader2 size={13} className="spin" color="var(--accent)" /> : isError ? <XCircle size={13} color="var(--bad)" /> : <CheckCircle2 size={13} color="var(--ok)" />}</span>
        <span className="step-text">{writing
          ? `${human(tool)}: writing its request${live?.argChars ? ` (${live.argChars.toLocaleString()} characters so far)` : ""}`
          : stepSummary(call.name, call.args)}</span>
        <span className="step-src">{src}</span>
        {running && (live?.startedAt || live?.pendingAt) && <span className="step-time">{fmtSecs((Date.now() - (live.startedAt || live.pendingAt)) / 1000)}</span>}
        {!running && ms ? <span className="step-time">{ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`}</span> : null}
        {open ? <ChevronDown size={12} className="muted" /> : <ChevronRight size={12} className="muted" />}
      </div>
      {gist.text && !open && <div className={`step-gist ${gist.tone}`}>{gist.text}</div>}
      {open && (
        <div className="step-body">
          <div className="section-title">What it sent <span className="faint mono">{call.name}</span>
            {job && <> · <a href={`#/jobs/${job[1]}`}>job {job[1]}</a></>}</div>
          {call.args == null && writing ? (
            <>
              <div className="tiny muted">Still being written{live?.argChars ? `: ${live.argChars.toLocaleString()} characters so far, the latest part below` : ""}.</div>
              {live?.argTail && <pre className="out" style={{ maxHeight: 220 }}>{"…" + live.argTail}</pre>}
            </>
          ) : call.args == null && raw ? (
            <>
              <div className="tiny" style={{ color: "var(--amber)" }}>It wasn't valid JSON, so nothing was run. The end of what the model wrote:</div>
              <pre className="out" style={{ maxHeight: 220 }}>{(raw.length > 4000 ? "…" : "") + raw.slice(-4000)}</pre>
            </>
          ) : (
            <pre className="out" style={{ maxHeight: 220 }}>{JSON.stringify(call.args, null, 2)}</pre>
          )}
          {(text || running) && (<><div className="section-title mt">What came back</div><pre className="out" style={{ maxHeight: 420 }}>{text || (writing ? "Nothing yet: the model is still writing the request." : "running...")}</pre></>)}
        </div>
      )}
    </div>
  );
}

/** The model's thinking: shown as it streams (the latest part), folded to one line afterwards. */
function Reasoning({ text, live }: { text: string; live?: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (live && ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [text, live]);
  if (!text) return null;
  const first = text.trim().split("\n").find((l) => l.trim()) || "";
  if (live)
    return (
      <div className="reasoning live">
        <div className="reasoning-head"><Brain size={12} /> Thinking</div>
        <div ref={ref} className="reasoning-live">{text.length > 1600 ? "…" + text.slice(-1600) : text}</div>
      </div>
    );
  return (
    <div className="reasoning" onClick={() => setOpen(!open)}>
      <div className="reasoning-head">{open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} <Brain size={12} />
        {open ? "Thinking" : <span className="ellipsis">{first.replace(/[*#_`]/g, "").slice(0, 140)}</span>}</div>
      {open && <div className="reasoning-full">{text}</div>}
    </div>
  );
}

/** One line under a turn: which model, how many steps, tokens or cost, when. */
function TurnUsage({ msgs }: { msgs: any[] }) {
  const as = msgs.filter((m) => m.role === "assistant");
  if (!as.length) return null;
  const last = as[as.length - 1];
  let inp = 0, out = 0, cached = 0, cost = 0;
  for (const m of as) {
    const u = m.usage || {};
    inp += u.input || 0; out += u.output || 0; cached += u.cache_read || 0; cost += u.cost_usd || 0;
  }
  const steps = as.reduce((n, m) => n + (Array.isArray(m.content) ? m.content.filter((b: any) => b.type === "tool_use" && !normTool(b.name).hidden).length
    : (m.content?.tool_calls || []).filter((t: any) => !normTool(t.name).hidden).length), 0);
  // Claude Code reports a cost at API prices however it signed in: say whether anything was actually charged.
  const via = as.map((m) => m.usage?.via).find(Boolean);
  const cc = as.some((m) => m.provider === "claude-code" || m.provider === "agent");
  const costText = !cost ? "" : via === "plan" ? ` · your Claude plan, not charged (≈$${cost.toFixed(2)} at API prices)`
    : via === "api" ? ` · ≈$${cost.toFixed(3)} charged to your Anthropic API key`
    : cc ? ` · ≈$${cost.toFixed(3)} at API prices (Claude Code's estimate; with your Claude sign-in it isn't charged)`
    : ` · ≈$${cost.toFixed(3)} at API prices`;
  return (
    <div className="turn-usage">
      {last.model}{steps ? ` · ${steps} step${steps === 1 ? "" : "s"}` : ""}{inp ? ` · ${inp.toLocaleString()} in / ${out.toLocaleString()} out` : ""}
      {cached ? ` · ${cached.toLocaleString()} cached` : ""}{costText} · {fmtTime(last.created, false)}
    </div>
  );
}

function AttachmentChips({ items, onRemove }: { items: any[]; onRemove?: (id: number) => void }) {
  if (!items?.length) return null;
  return (
    <div className="row wrap" style={{ gap: 6 }}>
      {items.map((a: any) => (
        <span key={a.file_id ?? a.id} className="pill" title={`sha256 ${a.sha256}`}>
          <FileIcon size={11} /> {a.name} <span className="faint">{fmtBytes(a.size)}</span>
          {onRemove && <button className="btn ghost sm" style={{ padding: 0 }} onClick={() => onRemove(a.id)}><X size={11} /></button>}
        </span>
      ))}
    </div>
  );
}

/** One of the user's messages; with `onEdit`, it can be edited and sent again (the chat carries on from it). */
function UserMsg({ m, onEdit, editing, setEditing }: { m: any; onEdit?: (id: number, text: string) => Promise<boolean>; editing: boolean; setEditing: (on: boolean) => void }) {
  const [text, setText] = useState(m.content.text || "");
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (editing) { setText(m.content.text || ""); ref.current?.scrollIntoView({ block: "center", behavior: "smooth" }); } }, [editing]);
  const send = async () => {
    if (!onEdit || !text.trim()) return;
    setBusy(true);
    const ok = await onEdit(m.id, text.trim());
    setBusy(false);
    if (ok) setEditing(false);
  };
  const atts = m.content.attachments?.length > 0 && <div style={{ marginBottom: 6 }}><AttachmentChips items={m.content.attachments} /></div>;
  if (editing && onEdit)
    return (
      <div className="msg user" ref={ref}>
        <div className="bubble editing">
          {atts}
          <textarea className="textarea" value={text} autoFocus rows={Math.min(14, Math.max(3, text.split("\n").length + 1))}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
              if (e.key === "Escape") setEditing(false);
            }} />
          <div className="tiny muted mt">Sending folds everything after this message away (kept as a record; no model sees it again), and the chat carries on from here.</div>
          <div className="row mt" style={{ gap: 6, justifyContent: "flex-end" }}>
            <button className="btn sm" onClick={() => setEditing(false)}>Cancel</button>
            <button className="btn primary sm" disabled={busy || !text.trim()} onClick={send}><Send size={12} /> Send</button>
          </div>
        </div>
      </div>
    );
  return (
    <div className="msg user" ref={ref}>
      {onEdit && (
        <div className="msg-actions">
          <button className="btn ghost sm" title="Edit this message and send it again" onClick={() => setEditing(true)}><Pencil size={12} /></button>
        </div>
      )}
      <div className="bubble">{atts}{m.content.text}</div>
    </div>
  );
}

/** What a flagged reply was doing when safeguards stopped it: shown for the user, never sent to a model. */
function FlaggedWork({ p }: { p: any }) {
  if (!p || !(p.reasoning || p.text || p.calls?.length)) return null;
  const calls = (p.calls || []).map((n: string) => { const t = normTool(n); return t.src ? `${t.tool} (${t.src})` : n; });
  return (
    <details className="mt flag-work">
      <summary>What it was doing when it was stopped{calls.length ? `: starting ${calls.join(", ")}` : ""}</summary>
      <div className="tiny muted mt">Incomplete, so it's kept here for you only: no model is sent it.</div>
      {p.reasoning && <Reasoning text={p.reasoning} />}
      {p.text && <div className="md mt" dangerouslySetInnerHTML={md(p.text)} />}
    </details>
  );
}

function Thread({ messages, providers, onRetry, onEdit, liveTools }: { messages: any[]; providers?: any[]; onRetry?: (provider: string, model: string) => Promise<void>; onEdit?: (id: number, text: string) => Promise<boolean>; liveTools?: Record<string, any> }) {
  const [editing, setEditing] = useState<number | null>(null);
  const results = useMemo(() => {
    const map: Record<string, any> = {};
    for (const m of messages) if (m.role === "tool") for (const r of m.content.results) map[r.tool_call_id] = r;
    return map;
  }, [messages]);
  // Suggestions show only on the latest flag, while nothing has been said or done after it.
  const activeFlag = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      if (m.gone) continue;
      if (m.role === "event" && m.content.kind === "refusal") return m.id;
      if (m.role === "user" || m.role === "assistant" || (m.role === "event" && m.content.kind === "model")) return null;
    }
    return null;
  }, [messages]);
  // The user message that started the flagged turn: the flag offers to edit it, or send it again as it was.
  const flagAsk = useMemo(() => {
    if (activeFlag == null) return null;
    let ask: any = null;
    for (const m of messages) {
      if (m.id === activeFlag) break;
      if (!m.gone && m.role === "user") ask = m;
    }
    return ask;
  }, [messages, activeFlag]);
  // A model's consecutive messages (its text, steps and their results) form one turn; messages an edit replaced are
  // folded together as one record.
  const groups = useMemo(() => {
    const out: any[] = [];
    for (const m of messages) {
      if (m.gone) {
        const last = out[out.length - 1];
        if (last && last.gone === m.gone) last.msgs.push(m);
        else out.push({ gone: m.gone, key: `g${m.id}`, msgs: [m] });
        continue;
      }
      if (m.role === "assistant" || m.role === "tool") {
        const last = out[out.length - 1];
        if (last && last.turn) last.msgs.push(m);
        else out.push({ turn: true, key: `t${m.id}`, msgs: [m] });
      } else out.push({ turn: false, key: `m${m.id}`, m });
    }
    return out;
  }, [messages]);
  const renderOne = (m: any) => {
        if (m.role === "user")
          return <UserMsg key={m.id} m={m} onEdit={onEdit} editing={editing === m.id} setEditing={(on) => setEditing(on ? m.id : null)} />;
        if (m.role === "event") {
          const e = m.content;
          if (e.kind === "refusal")
            return (
              <div key={m.id} className="callout warn small">
                <div className="row"><Octagon size={14} color="var(--amber)" /><b>{e.model} declined this {e.soft ? "in its reply" : "request"}</b>{e.category && !e.soft && <span className="pill">{e.category}</span>}</div>
                {e.why && <div className="mt"><b>Why:</b> {e.why}</div>}
                {e.text && <div className="mt">{e.text}</div>}
                {e.cvp && <div className="mt"><b>Your account's Cyber Verification Program status:</b> <span className="mono">{cvpText(e.cvp)}</span></div>}
                <FlaggedWork p={e.partial} />
                <div className="mt muted">Flagged and recorded in the Timeline. Nothing was sent to another model: that's your call. You can add context
                  (which device, that it's yours and in scope, what you're trying to learn), split the step into smaller ones, or continue with another model.</div>
                {m.id === activeFlag && onEdit && flagAsk && (
                  <div className="row wrap mt" style={{ gap: 6 }}>
                    <button className="btn sm" onClick={() => setEditing(flagAsk.id)}><Pencil size={12} /> Edit your message and try again</button>
                    <button className="btn sm" onClick={() => onEdit(flagAsk.id, flagAsk.content.text || "")}
                      title="Send your message again as it was, to the chat's model (this flag and what came after it are folded away, kept as a record)">
                      <RotateCcw size={12} /> Try again as it was</button>
                  </div>
                )}
                {m.id === activeFlag && onRetry && providers && <RetryPicker flagged={e.model} providers={providers} onRetry={onRetry} />}
              </div>
            );
          if (e.kind === "compacted")
            return (
              <details key={m.id} className="callout small compacted">
                <summary><Shrink size={13} /> {e.text}</summary>
                <div className="md mt" dangerouslySetInnerHTML={md(e.summary || "")} />
              </details>
            );
          if (e.kind === "loop")
            return <div key={m.id} className="callout warn small"><Repeat2 size={13} /> {e.text}</div>;
          if (e.kind === "cut")
            return <div key={m.id} className="callout warn small"><TimerOff size={13} /> {e.text}</div>;
          return <div key={m.id} className={`callout small ${e.kind === "error" ? "bad" : ""}`}>{e.kind === "error" && <AlertTriangle size={13} />} {e.text}</div>;
        }
        return null;
  };
  const parts = (m: any) => {
    if (m.role !== "assistant") return null;
    const c = m.content;
    if (m.format === "anthropic")
      return c.map((b: any, i: number) =>
        b.type === "thinking" ? <Reasoning key={`${m.id}-${i}`} text={b.thinking} /> :
        b.type === "text" ? <div key={`${m.id}-${i}`} className="md" dangerouslySetInnerHTML={md(b.text)} /> :
        b.type === "tool_use" ? <ToolCard key={b.id} call={{ id: b.id, name: b.name, args: b.input }} result={results[b.id]} live={liveTools?.[b.id]} /> : null);
    return [
      <Reasoning key={`${m.id}-r`} text={c.reasoning} />,
      c.text ? <div key={`${m.id}-t`} className="md" dangerouslySetInnerHTML={md(c.text)} /> : null,
      ...(c.tool_calls || []).map((t: any) => <ToolCard key={t.id} call={t} result={results[t.id]} live={liveTools?.[t.id]} />),
    ];
  };
  return (
    <>
      {groups.map((g: any) => g.gone ? (
        <details key={g.key} className="callout small gone-block">
          <summary><RotateCcw size={12} /> Before your edit: {g.msgs.length} message{g.msgs.length === 1 ? "" : "s"}, kept as a record (no model sees them)</summary>
          <div className="gone-thread"><Thread messages={g.msgs.map((m: any) => ({ ...m, gone: null }))} providers={providers} /></div>
        </details>
      ) : g.turn ? (
        <div key={g.key} className="msg assistant">
          {g.msgs.map(parts)}
          <TurnUsage msgs={g.msgs} />
        </div>
      ) : <div key={g.key} style={{ display: "contents" }}>{renderOne(g.m)}</div>)}
    </>
  );
}

/** What the model is producing right now and isn't saved yet: its thinking, text, and steps not yet in the thread. */
function LiveTurn({ live, saved }: { live: any; saved?: Set<string> }) {
  if (!live) return null;
  const pending = live.order.filter((id: string) => !saved?.has(id) && live.tools[id]?.name);
  if (!live.text && !live.thinking && !pending.length) return null;
  return (
    <div className="msg assistant live-turn">
      <Reasoning text={live.thinking} live />
      {live.text && <div className="md" dangerouslySetInnerHTML={md(live.text)} />}
      {pending.map((id: string) => <ToolCard key={id} call={live.tools[id]} live={live.tools[id]} />)}
    </div>
  );
}

/** While a chat works: what it's doing now, for how long, how many steps, and a running Kali job's latest output. */
function StatusBar({ live, chat }: { live: any; chat: any }) {
  const [, tick] = useState(0);
  const [open, setOpen] = useState(false);
  const [job, setJob] = useState<any>(null);
  useEffect(() => { const t = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(t); }, []);
  const running = live ? live.order.map((id: string) => live.tools[id]).filter((t: any) => t && t.startedAt && !t.ended) : [];
  const cur = running[running.length - 1];
  const curSrc = cur ? normTool(cur.name).src : "";
  useEffect(() => {
    if (!cur || !/Kali|LAN worker/.test(curSrc)) { setJob(null); return; }
    let stop = false;
    const poll = async () => {
      if (Date.now() - cur.startedAt < 3000) return;
      try {
        const jobs = (await api("/jobs?all=1")).jobs || [];
        const since = cur.startedAt - 15000;
        const j = jobs.find((x: any) => x.running && Date.parse(x.started) >= since);
        if (!j) return;
        const d = await api(`/jobs/${j.id}?chars=4000`);
        if (!stop) setJob({ id: j.id, text: d.text || "" });
      } catch { /* the bar just shows less */ }
    };
    poll();
    const t = setInterval(poll, 3000);
    return () => { stop = true; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cur?.id, curSrc]);
  if (!live) return null;
  const secs = live.started ? (Date.now() - live.started) / 1000 : 0;
  let doing: string;
  if (cur) doing = `${stepSummary(cur.name, cur.args)} · ${fmtSecs((Date.now() - cur.startedAt) / 1000)}`;
  else if (live.text) doing = "Writing the reply";
  else if (live.thinking) doing = "Thinking: " + (live.thinking.trim().split("\n").pop() || "").slice(0, 160);
  else doing = live.notices[live.notices.length - 1] || "Waiting for the model";
  const tail = job ? job.text.replace(/\r/g, "").split("\n").filter((l: string) => l.trim() && !l.startsWith("# job")).slice(-8).join("\n") : "";
  return (
    <div className="statusbar">
      <div className="statusbar-row" onClick={() => setOpen(!open)} title="Click for what happened along the way">
        <Loader2 size={14} className="spin" color="var(--accent)" />
        <span className="statusbar-doing ellipsis">{doing}</span>
        <span className="statusbar-meta">{live.model || chat.model}{live.steps ? ` · ${live.steps} step${live.steps === 1 ? "" : "s"}` : ""} · {fmtSecs(secs)}</span>
        {open ? <ChevronDown size={12} className="muted" /> : <ChevronRight size={12} className="muted" />}
      </div>
      {tail && <pre className="statusbar-tail" title={`latest output of job ${job.id}`}>{tail}</pre>}
      {open && live.notices.length > 0 && <div className="statusbar-log">{live.notices.slice(-12).map((n: string, i: number) => <div key={i}>{n}</div>)}</div>}
    </div>
  );
}

/* ---------- one chat: data + live events ---------- */

const EMPTY_LIVE = () => ({ text: "", thinking: "", tools: {} as Record<string, any>, order: [] as string[], notices: [] as string[], started: 0, steps: 0, model: "" });

function useChat(id: string | null, onDone?: () => void) {
  const toast = useToast();
  const [data, setData] = useState<any>(null);
  const [live, setLive] = useState<any>(null);
  const [ctx, setCtx] = useState<any>(null);
  const esRef = useRef<EventSource | null>(null);
  const load = useCallback(async () => {
    if (!id) return;
    try { setData(await api(`/chats/${id}`)); } catch (e: any) { toast(e.message, "error"); }
  }, [id, toast]);
  const follow = useCallback(() => {
    if (!id) return;
    esRef.current?.close();
    const es = new EventSource(`/api/chats/${id}/events`);
    esRef.current = es;
    setLive(EMPTY_LIVE());
    es.addEventListener("idle", () => { es.close(); setLive(null); });
    es.onmessage = (msg) => {
      const ev = JSON.parse(msg.data);
      setLive((l: any) => {
        l = l || EMPTY_LIVE();
        if (!l.started) l = { ...l, started: ev.t ? ev.t * 1000 : Date.now() };
        switch (ev.type) {
          case "start": return { ...l, model: ev.model || l.model };
          case "text": return { ...l, text: l.text + ev.delta };
          case "thinking": return { ...l, thinking: l.thinking + ev.delta };
          case "tool_pending":
            if (l.tools[ev.id]) return l;
            return { ...l, tools: { ...l.tools, [ev.id]: { id: ev.id, name: ev.name, args: null, pendingAt: Date.now() } }, order: [...l.order, ev.id] };
          case "tool_args": {
            const t = l.tools[ev.id] || { id: ev.id, name: ev.name, args: null, pendingAt: Date.now() };
            return { ...l, tools: { ...l.tools, [ev.id]: { ...t, argChars: ev.chars, argTail: ev.tail } },
              order: l.order.includes(ev.id) ? l.order : [...l.order, ev.id] };
          }
          case "tool_start": {
            const fresh = !l.tools[ev.id]?.startedAt && !normTool(ev.name || "").hidden;
            return { ...l, steps: fresh ? l.steps + 1 : l.steps,
              tools: { ...l.tools, [ev.id]: { ...(l.tools[ev.id] || {}), id: ev.id, name: ev.name, args: ev.args, startedAt: l.tools[ev.id]?.startedAt || Date.now() } },
              order: l.order.includes(ev.id) ? l.order : [...l.order, ev.id] };
          }
          case "tool_end": return { ...l, tools: { ...l.tools, [ev.id]: { ...(l.tools[ev.id] || { id: ev.id, name: ev.name }), ended: true, endedAt: Date.now(), error: ev.error, ms: ev.ms, preview: ev.preview, raw: ev.raw } } };
          case "notice": return { ...l, notices: [...l.notices, ev.text] };
          case "discard": return { ...l, text: "", thinking: "", tools: {}, order: [] };
          default: return l;
        }
      });
      if (ev.type === "context") setCtx({ used: ev.used, limit: ev.limit, source: ev.source });
      if (ev.type === "compacted") load();
      if (ev.type === "saved") {
        load();
        // the saved message now holds the text and thinking; steps stay here so their cards keep their live state
        setLive((l: any) => (l ? { ...l, text: "", thinking: "" } : l));
      }
      if (ev.type === "done") {
        es.close();
        setLive(null);
        load();
        onDone?.();
      }
    };
  }, [id, load, onDone]);
  useEffect(() => {
    setData(null);
    setLive(null);
    setCtx(null);
    load();
    return () => esRef.current?.close();
  }, [id, load]);
  useEffect(() => {
    if (data?.chat?.running && !live) follow();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.chat?.id, data?.chat?.running]);
  return { data, setData, live, load, follow, ctx };
}

/* ---------- composer with attachments ---------- */

function Composer({ running, onSend, onStop, placeholder }: { running: boolean; onSend: (text: string, files: any[]) => Promise<boolean>; onStop: () => void; placeholder?: string }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [files, setFiles] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [menu, setMenu] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const recent = useData(() => (menu ? api("/files") : Promise.resolve(null)), [menu]);

  const upload = async (list: FileList | null) => {
    if (!list?.length) return;
    const form = new FormData();
    Array.from(list).forEach((f) => form.append("file", f, f.name));
    form.append("note", "attached in chat");
    setBusy(true);
    try {
      const r = await api("/files/upload", { form });
      setFiles((f) => [...f, ...r.files]);
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); setMenu(false); }
  };
  const send = async () => {
    if (!text.trim() || running) return;
    setBusy(true);
    const ok = await onSend(text, files);
    setBusy(false);
    if (ok) { setText(""); setFiles([]); }
  };
  return (
    <div className={`composer-wrap ${over ? "over" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}>
      {files.length > 0 && <div style={{ padding: "8px 14px 0" }}><AttachmentChips items={files} onRemove={(id) => setFiles((f) => f.filter((x) => x.id !== id))} /></div>}
      <div className="composer">
        <div style={{ position: "relative" }}>
          <button className="btn ghost" title="Attach files" onClick={() => setMenu(!menu)}><Paperclip size={15} /></button>
          {menu && (
            <div className="project-menu" style={{ bottom: "calc(100% + 6px)", top: "auto", width: 340, left: 0 }}>
              <div className="project-item" onClick={() => input.current?.click()}><Upload size={14} /> Upload from this PC</div>
              <div className="nav-section" style={{ padding: "8px 8px 4px" }}>Files in this project</div>
              {(recent.data?.files || []).slice(0, 30).map((f: any) => (
                <div key={f.id} className="project-item" onClick={() => { if (!files.some((x) => x.id === f.id)) setFiles([...files, f]); setMenu(false); }}>
                  <FileIcon size={13} className="muted" /><span className="ellipsis grow">{f.name}</span><span className="tiny faint">{fmtBytes(f.size)}</span>
                </div>
              ))}
              {recent.data && !recent.data.files?.length && <div className="tiny muted" style={{ padding: 8 }}>None yet.</div>}
            </div>
          )}
          <input ref={input} type="file" multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
        </div>
        <textarea className="textarea" rows={3} disabled={busy}
          placeholder={running ? "Working... you can stop it, or wait" : placeholder || "Message (Enter to send, Shift+Enter for a new line). Drop files here to attach."}
          value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        {running ? (
          <button className="btn danger" onClick={onStop}><Square size={13} /> Stop</button>
        ) : (
          <button className="btn primary" disabled={!text.trim() || busy} onClick={send}><Send size={13} /> Send</button>
        )}
      </div>
    </div>
  );
}

function cvpText(c: any): string {
  if (typeof c !== "object" || !c) return String(c);
  return Object.entries(c).filter(([, v]) => v != null && v !== "").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ");
}

// Claude Code's models offered after a flag, newest first (providers.py lists the same for the lead).
const CC_RETRY_MODELS = ["claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5"];

/** After a flag: suggest other models. Nothing switches until the user clicks. When Claude Code was flagged, it's
 *  offered again on another model: it runs on the user's Claude sign-in (where their Cyber Verification Program status
 *  applies), which API keys don't share. */
function RetryPicker({ flagged, providers, onRetry }: { flagged: string; providers: any[]; onRetry: (provider: string, model: string) => Promise<void> }) {
  const usable = providers.filter((p) => p.usable);
  const cc = usable.find((p) => p.kind === "claude-code");
  const fromCC = /claude code/i.test(flagged || "");
  // "Claude Code (claude-opus-5-5)" -> claude-opus-5-5; Claude Code's own default and "opus" mean its newest Opus
  const said = ((flagged || "").match(/\(([^()]+)\)\s*$/) || [])[1] || "";
  const flaggedModel = !fromCC ? "" : ["", "default", "opus"].includes(said) ? CC_RETRY_MODELS[0] : said;
  const after = CC_RETRY_MODELS.indexOf(flaggedModel);
  const [ccModel, setCcModel] = useState(fromCC ? CC_RETRY_MODELS[after + 1] || CC_RETRY_MODELS.find((m) => m !== flaggedModel) || CC_RETRY_MODELS[0] : CC_RETRY_MODELS[0]);
  const [pick, setPick] = useState<any>({ provider: (usable.find((p) => p.id === "anthropic") || usable[0])?.id || "", model: "" });
  const [busy, setBusy] = useState(false);
  const go = async (provider: string, model: string) => { setBusy(true); try { await onRetry(provider, model); } finally { setBusy(false); } };
  return (
    <div className="retry-pick mt">
      <div className="small"><b>Continue with another model</b> <span className="muted">(it picks up from the last step; you choose, nothing switches by itself)</span></div>
      {cc && (
        <div className="row wrap mt" style={{ gap: 6 }}>
          <button className="btn primary sm" disabled={busy || ccModel === flaggedModel} onClick={() => go(cc.id, ccModel)}
            title="Claude Code in the agents container, signed in as you: your Claude plan, where your Cyber Verification Program status applies">
            Continue with Claude Code, signed in as you, on
          </button>
          <select className="select" style={{ width: 180 }} value={ccModel} onChange={(e) => setCcModel(e.target.value)}>
            {CC_RETRY_MODELS.map((m) => <option key={m} value={m} disabled={m === flaggedModel}>{m}{m === flaggedModel ? " (flagged)" : ""}</option>)}
          </select>
        </div>
      )}
      <div className="row wrap mt" style={{ gap: 6 }}>
        <ModelPicker value={pick} providers={usable} onChange={(p) => setPick({ ...pick, ...p })} />
        <button className="btn sm" disabled={busy || !pick.provider || !pick.model} onClick={() => go(pick.provider, pick.model)}>Continue with this model</button>
      </div>
      {cc && <div className="tiny muted mt">Claude Code runs on your Claude sign-in, where your Cyber Verification Program status applies. API
        models run on your API key's organization, which may not have that status, so they can decline what Claude Code allows.</div>}
    </div>
  );
}

/* ---------- model picking ---------- */

function useModels(provider: string) {
  const [models, setModels] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const load = useCallback(async (refresh = false) => {
    if (!provider) return;
    try {
      const r = await api(`/models?provider=${provider}${refresh ? "&refresh=1" : ""}`);
      setModels(r.models || []);
      setNote(r.error || "");
    } catch (e: any) { setNote(e.message); }
  }, [provider]);
  useEffect(() => { load(); }, [load]);
  return { models, note, load };
}

/* The model box. Opening it (click, the arrow, or Down) lists every model with the current one marked; typing
   filters. A browser datalist filtered by the text already in the box, so with a model picked it showed only that
   one. A name that isn't listed can still be typed; it's used when the box loses focus or on Enter, never per key. */
function ModelCombo({ value, models, onPick }: { value: string; models: string[]; onPick: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(value);
  const [typed, setTyped] = useState(false);
  const [hi, setHi] = useState(-1);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const justFocused = useRef(false);
  useEffect(() => { if (!open) setText(value); }, [value, open]);
  const q = text.trim().toLowerCase();
  const shown = typed && q ? models.filter((m) => m.toLowerCase().includes(q)) : models;
  useEffect(() => {
    if (open && hi >= 0) (list.current?.children[hi] as HTMLElement | undefined)?.scrollIntoView({ block: "nearest" });
  }, [open, hi, shown.length]);
  const show = () => { setTyped(false); setHi(models.indexOf(value)); setOpen(true); };
  const shut = (commit: boolean) => {
    const t = text.trim();
    setOpen(false);
    setTyped(false);
    if (commit && t && t !== value) onPick(t);
    else setText(value);
  };
  const pick = (m: string) => {
    setText(m);
    setOpen(false);
    setTyped(false);
    if (m !== value) onPick(m);
  };
  const keep = (e: { preventDefault: () => void }) => e.preventDefault(); // clicks in the list keep focus in the box
  return (
    <div className="model-combo">
      <input ref={input} className="input mono" value={text} placeholder="model" role="combobox" aria-expanded={open}
        aria-autocomplete="list" spellCheck={false} autoComplete="off"
        onFocus={(e) => { e.target.select(); justFocused.current = true; show(); }}
        onMouseUp={(e) => { if (justFocused.current) { e.preventDefault(); justFocused.current = false; } }}
        onClick={() => { if (!open) show(); }}
        onBlur={() => { justFocused.current = false; if (open || text.trim() !== value) shut(true); }}
        onChange={(e) => { setText(e.target.value); setTyped(true); setOpen(true); setHi(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            if (!open) show();
            else setHi(Math.min(shown.length - 1, hi + 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setHi(Math.max(0, hi - 1));
          } else if (e.key === "Enter") {
            e.preventDefault();
            if (open && hi >= 0 && hi < shown.length) pick(shown[hi]);
            else shut(true);
          } else if (e.key === "Escape" && open) {
            e.preventDefault();
            shut(false);
          }
        }} />
      <button type="button" className="model-combo-arrow" tabIndex={-1} title="Show all models" onMouseDown={keep}
        onClick={() => {
          if (open) return shut(false);
          if (document.activeElement !== input.current) input.current?.focus();
          else show();
        }}>
        <ChevronDown size={14} />
      </button>
      {open && (
        <div className="model-combo-list" role="listbox" ref={list} onMouseDown={keep}>
          {shown.map((m, i) => (
            <div key={m} role="option" aria-selected={m === value} title={m}
              className={`model-combo-item${i === hi ? " hi" : ""}${m === value ? " cur" : ""}`}
              onMouseEnter={() => setHi(i)} onClick={() => pick(m)}>
              {m}
            </div>
          ))}
          {!shown.length && (
            <div className="model-combo-empty">
              {models.length ? "No listed model matches. Press Enter to use this name anyway." : "No models listed. Type a name, or refresh the list."}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ModelPicker({ value, providers, onChange }: { value: any; providers: any[]; onChange: (p: any) => void }) {
  const { models, note, load } = useModels(value.provider);
  const prov = providers.find((p) => p.id === value.provider);
  // Changing the provider picks its default model at once, so the change is saved and the chat really switches
  // (with an empty model nothing was saved and the chat silently stayed on the old provider).
  const pickProvider = async (provider: string) => {
    let model = provider === "anthropic" || provider === "claude-code" ? "claude-opus-5-5" : "";
    if (!model) {
      const r = await api(`/models?provider=${provider}`).catch(() => ({ models: [] }));
      model = r.models?.[0] || "";
    }
    onChange({ provider, model });
  };
  return (
    <div className="row wrap" style={{ gap: 6 }}>
      <select className="select" style={{ width: 170 }} value={value.provider} onChange={(e) => pickProvider(e.target.value)}>
        {providers.map((p) => <option key={p.id} value={p.id} disabled={!p.usable}>{p.label}{p.usable ? "" : p.kind === "claude-code" ? " (no sign-in)" : " (no key)"}</option>)}
      </select>
      <ModelCombo value={value.model || ""} models={models} onPick={(m) => onChange({ model: m })} />
      <button className="btn ghost sm" title="Refresh the model list" onClick={() => load(true)}><RefreshCw size={12} /></button>
      {prov?.kind === "anthropic" && (
        <select className="select" style={{ width: 120 }} value={value.effort || ""} onChange={(e) => onChange({ effort: e.target.value })} title="Effort: how hard Claude thinks">
          <option value="">effort: default</option>
          {["low", "medium", "high", "xhigh", "max"].map((e) => <option key={e} value={e}>effort: {e}</option>)}
        </select>
      )}
      {(prov?.id === "jan" || prov?.id === "llamacpp") && (
        <select className="select" style={{ width: 156 }} value={["low", "xhigh"].includes(value.effort) ? value.effort : "medium"}
          onChange={(e) => onChange({ effort: e.target.value })}
          title="How long the local model thinks before each step (Qwen models; others ignore it). High makes it re-check everything and can go in circles for minutes. With llama.cpp, a level the model doesn't have becomes the nearest one it has.">
          <option value="low">thinking: low</option>
          <option value="medium">thinking: medium</option>
          <option value="xhigh">thinking: high</option>
        </select>
      )}
      {note && <span className="tiny" style={{ color: "var(--amber)" }}>{note}</span>}
    </div>
  );
}

/* ---------- the chat's helper ---------- */

const HELPER_GROUPS = [["agent", "Agents (your sign-in)"], ["api", "API models (your key)"], ["local", "Local models"], ["missing", "Not ready"]];

/** Who gets this chat's hand-offs. With a pick, the console sends every hand-off to it (the model can't choose another);
 *  "model picks" leaves it to the lead model. `saved` changes after each settings save, so the list follows the lead. */
function HelperMenu({ chatId, saved, onPicked }: { chatId: string; saved: number; onPicked: () => void }) {
  const toast = useToast();
  const [info, setInfo] = useState<any>(null);
  const refresh = useCallback(() => api(`/chats/${chatId}/helpers`).then(setInfo).catch(() => setInfo(null)), [chatId]);
  useEffect(() => { refresh(); }, [refresh, saved]);
  if (!info?.choices?.length) return null;
  const pick = async (helper: string) => {
    setInfo({ ...info, helper });
    try { await api(`/chats/${chatId}/settings`, { body: { helper } }); } catch (e: any) { toast(e.message, "error"); }
    refresh();
    onPicked();
  };
  return (
    <select className={`select helper-pick ${info.helper ? "on" : ""}`} value={info.helper} onChange={(e) => pick(e.target.value)}
      title="Who does this chat's hand-offs. Pick one and every hand-off goes to it; otherwise the model chooses each time.">
      <option value="">helper: model picks{info.default_label ? ` (default ${info.default_label})` : ""}</option>
      {HELPER_GROUPS.map(([kind, label]) => {
        const cs = info.choices.filter((c: any) => c.kind === kind);
        return cs.length ? (
          <optgroup key={kind} label={label}>
            {cs.map((c: any) => <option key={c.id} value={c.id}>helper: {c.label}</option>)}
          </optgroup>
        ) : null;
      })}
    </select>
  );
}

/* ---------- single chat ---------- */

function SingleChat({ id, providers, onChanged }: { id: string; providers: any[]; onChanged: () => void }) {
  const toast = useToast();
  const { data, setData, live, load, follow, ctx } = useChat(id, onChanged);
  const [saved, setSaved] = useState(0);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [data?.messages?.length, live?.text, live?.order?.length]);
  const savedIds = useMemo(() => {
    const ids = new Set<string>();
    for (const m of data?.messages || []) {
      if (m.role !== "assistant") continue;
      if (Array.isArray(m.content)) m.content.forEach((b: any) => b.type === "tool_use" && ids.add(b.id));
      else (m.content?.tool_calls || []).forEach((t: any) => ids.add(t.id));
    }
    return ids;
  }, [data?.messages]);
  if (!data) return <div className="muted" style={{ padding: 20 }}>Loading...</div>;
  const isLocal = !!providers.find((p) => p.id === data.chat.provider)?.local;
  const via = isLocal && data.chat.tools.includes(VIA);
  const kind = providers.find((p) => p.id === data.chat.provider)?.kind;
  const hasHelpers = via || (!isLocal && kind !== "claude-code" && data.chat.tools.includes("team"));
  const update = async (patch: any) => {
    const next = { ...data.chat, ...patch };
    setData({ ...data, chat: next });
    if (patch.model === "") return;
    try {
      await api(`/chats/${id}/settings`, { body: patch });
      localStorage.setItem(LAST, JSON.stringify({ provider: next.provider, model: next.model, effort: next.effort, tools: next.tools }));
      setSaved((n) => n + 1);
      if (patch.model || patch.tools || patch.provider) load();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const send = async (text: string, files: any[]) => {
    try {
      await api(`/chats/${id}/send`, { body: { text, attachments: files.map((f) => f.id) } });
      await load();
      follow();
      onChanged();
      return true;
    } catch (e: any) { toast(e.message, "error"); return false; }
  };
  const edit = async (messageId: number, text: string) => {
    try {
      await api(`/chats/${id}/edit`, { body: { message_id: messageId, text } });
      await load();
      follow();
      onChanged();
      return true;
    } catch (e: any) { toast(e.message, "error"); return false; }
  };
  const retry = async (provider: string, model: string) => {
    try {
      await api(`/chats/${id}/retry`, { body: { provider, model } });
      await load();
      follow();
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <>
      <div className="chat-head">
        <ModelPicker value={data.chat} providers={providers} onChange={update} />
        <ContextMeter chat={data.chat} ctx={ctx} busy={!!live || data.chat.running} writing={live ? live.thinking.length + live.text.length + Object.values(live.tools || {}).reduce((n: number, t: any) => n + (t.startedAt || t.ended ? 0 : t.argChars || 0), 0) : 0} isClaude={["anthropic", "claude-code"].includes(providers.find((p) => p.id === data.chat.provider)?.kind)}
          onCompact={async () => {
            try { await api(`/chats/${id}/compact`, { body: {} }); follow(); } catch (e: any) { toast(e.message, "error"); }
          }} />
        <div className="chips right">
          {isLocal && (
            <>
              <button className={`chip via ${via ? "on" : ""}`}
                title={"Keeps this local model's context small: it gets only the helper tools (about 1.5K tokens instead of ~15K) "
                  + "and hands the tool work to Claude Code, the other agents or an API model, which use the sources on the right "
                  + "and report back. Helpers use your Claude plan or API credits."}
                onClick={() => update({ tools: via ? data.chat.tools.filter((x: string) => x !== VIA) : [...data.chat.tools, VIA] })}>
                <Users size={11} /> Tools via helpers
              </button>
              {via && <HelperMenu chatId={id} saved={saved} onPicked={load} />}
              {via && <span className="tiny muted chips-note">helpers get:</span>}
            </>
          )}
          {hasHelpers && !via && <HelperMenu chatId={id} saved={saved} onPicked={load} />}
          {SOURCES.filter((s) => !(via && s.id === "team") && !site.off[s.id]).map((s) => (
            <button key={s.id} className={`chip ${data.chat.tools.includes(s.id) ? "on" : ""}`}
              onClick={() => update({ tools: data.chat.tools.includes(s.id) ? data.chat.tools.filter((x: string) => x !== s.id) : [...data.chat.tools, s.id] })}>{s.label}</button>
          ))}
        </div>
      </div>
      <div className="chat-thread">
        {data.messages.length === 0 && !live && (
          <div className="muted small" style={{ padding: "30px 10px", textAlign: "center" }}>
            Say what you want to do: "this is the device at 192.168.50.20, find out what it runs", or attach a capture, binary or
            firmware image and ask about it. The model knows the project, the scope rules and the tools.
          </div>
        )}
        <Thread messages={data.messages} providers={providers} onRetry={!live && !data.chat.running ? retry : undefined}
          onEdit={!live && !data.chat.running && data.chat.provider !== "agent" ? edit : undefined} liveTools={live?.tools} />
        <LiveTurn live={live} saved={savedIds} />
        <div ref={endRef} />
      </div>
      {live && <StatusBar live={live} chat={data.chat} />}
      <Composer running={!!live || data.chat.running} onSend={send} onStop={() => api(`/chats/${id}/stop`, { body: {} })} />
    </>
  );
}

/* ---------- context window ---------- */

// `writing`: characters the model has streamed in this step (thinking + reply). The server's figure is the prompt at
// the start of the step, so without this the meter stood still through minutes of thinking.
function ContextMeter({ chat, ctx, busy, isClaude, onCompact, writing = 0 }: { chat: any; ctx: any; busy: boolean; isClaude: boolean; onCompact: () => void; writing?: number }) {
  if (isClaude) return null;
  const limit = ctx?.limit ?? chat.ctx_limit;
  const base = ctx?.used ?? chat.ctx_used;
  const extra = busy && writing ? Math.round(writing / 4) : 0;
  const used = base != null ? base + extra : base;
  const k = (n: number) => (n >= 10000 ? `${Math.round(n / 1000)}K` : n.toLocaleString());
  const pct = used && limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <div className="ctx-meter" title={limit ? `About ${used?.toLocaleString()} of ${limit.toLocaleString()} tokens in use${extra ? `, about ${extra.toLocaleString()} of them being written now` : ""}${ctx?.source ? ` (window: ${ctx.source})` : ""}. Past 75% the chat is compacted automatically.` : "Context use shows after the first message."}>
      <div className="ctx-bar"><div className={pct > 75 ? "hot" : ""} style={{ width: `${pct}%` }} /></div>
      <span className="tiny muted">{limit ? `${k(used || 0)} / ${k(limit)}` : "context"}</span>
      <button className="btn ghost sm" disabled={busy} onClick={onCompact} title="Summarize the older part of this chat now"><Shrink size={12} /> Compact</button>
    </div>
  );
}

/* ---------- side by side ---------- */

function Column({ id, kick, onDone }: { id: string; kick: number; onDone: () => void }) {
  const { data, live, load, follow } = useChat(id, onDone);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { if (kick) { load().then(follow); } }, [kick]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [data?.messages?.length, live?.text]);
  return (
    <div className="compare-col">
      <div className="compare-col-head">
        <span className="mono small ellipsis grow">{data?.chat?.model || "..."}</span>
        {(live || data?.chat?.running) ? <Loader2 size={13} className="spin" color="var(--accent)" /> : null}
        <a className="btn ghost sm" href={`#/chat/${id}`} title="Continue with this model only"><ExternalLink size={12} /></a>
      </div>
      <div className="chat-thread">
        {data && <Thread messages={data.messages} />}
        <LiveTurn live={live} />
        <div ref={endRef} />
      </div>
    </div>
  );
}

function GroupChat({ grp, ids, onChanged }: { grp: string; ids: string[]; onChanged: () => void }) {
  const toast = useToast();
  const [kick, setKick] = useState(0);
  const [runningCount, setRunningCount] = useState(0);
  const send = async (text: string, files: any[]) => {
    try {
      await api(`/groups/${grp}/send`, { body: { text, attachments: files.map((f) => f.id) } });
      setKick((k) => k + 1);
      setRunningCount(ids.length);
      onChanged();
      return true;
    } catch (e: any) { toast(e.message, "error"); return false; }
  };
  const stopAll = () => ids.forEach((id) => api(`/chats/${id}/stop`, { body: {} }));
  return (
    <>
      <div className="chat-head"><Columns2 size={15} className="muted" /><span className="small muted">Side by side: the same messages go to every model; each keeps its own chat.</span></div>
      <div className="compare-grid" style={{ gridTemplateColumns: `repeat(${ids.length}, minmax(0, 1fr))` }}>
        {ids.map((id) => <Column key={id} id={id} kick={kick} onDone={() => { setRunningCount((n) => Math.max(0, n - 1)); onChanged(); }} />)}
      </div>
      <Composer running={runningCount > 0} onSend={send} onStop={stopAll} placeholder="Message to every model (Enter to send). Drop files here to attach." />
    </>
  );
}

function CompareDialog({ providers, onClose, onCreated }: { providers: any[]; onClose: () => void; onCreated: (grp: string) => void }) {
  const toast = useToast();
  const usable = providers.filter((p) => p.usable);
  const [members, setMembers] = useState<any[]>(() => usable.slice(0, 2).map((p) => ({ provider: p.id, model: p.id === "anthropic" ? "claude-opus-5-5" : "", effort: "" })));
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const create = async () => {
    setBusy(true);
    try {
      const r = await api("/compare", { body: { text, members } });
      onCreated(r.group);
    } catch (e: any) { toast(e.message, "error"); } finally { setBusy(false); }
  };
  return (
    <Modal title="Ask several models side by side" onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={busy || !text.trim() || members.some((m) => !m.model)} onClick={create}><Columns2 size={13} /> Ask all</button></>}>
      <div className="muted small">Each model gets its own chat with the same tools and project; you can continue any of them alone afterwards. Local models answer one at a time.</div>
      {members.map((m, i) => (
        <div key={i} className="row">
          <ModelPicker value={m} providers={providers} onChange={(p) => setMembers(members.map((x, j) => (j === i ? { ...x, ...p } : x)))} />
          {members.length > 2 && <button className="btn ghost sm" onClick={() => setMembers(members.filter((_, j) => j !== i))}><X size={13} /></button>}
        </div>
      ))}
      {members.length < 4 && <div><button className="btn sm" onClick={() => setMembers([...members, { provider: usable[0]?.id || "jan", model: "", effort: "" }])}><Plus size={12} /> Add a model</button></div>}
      <div className="field"><label>Message</label><textarea className="textarea" value={text} onChange={(e) => setText(e.target.value)} placeholder="What should they all look at?" /></div>
    </Modal>
  );
}

/* ---------- page ---------- */

export default function Chat({ arg }: { arg?: string }) {
  const toast = useToast();
  const list = useData(() => api("/chats"), [], 8000);
  const providers = useData(() => api("/providers"), []);
  const [comparing, setComparing] = useState(false);
  const [showList, setShowList] = useState(false);
  const [deleting, setDeleting] = useState<any>(null);
  const provs = providers.data?.providers || [];
  const chats = list.data?.chats || [];
  const isGroup = arg?.startsWith("group/");
  const grp = isGroup ? arg!.slice(6) : null;
  const chatId = !isGroup && arg ? arg : null;
  const groupIds = grp ? chats.filter((c: any) => c.grp === grp).map((c: any) => c.id).reverse() : [];

  // One list entry per comparison, one per ordinary chat.
  const entries = useMemo(() => {
    const seen = new Set<string>();
    const out: any[] = [];
    for (const c of chats) {
      if (c.grp) {
        if (seen.has(c.grp)) continue;
        seen.add(c.grp);
        const members = chats.filter((x: any) => x.grp === c.grp);
        out.push({ key: `g-${c.grp}`, href: `#/chat/group/${c.grp}`, title: c.title, sub: members.map((x: any) => x.model).join(" · "),
          running: members.some((x: any) => x.running), active: grp === c.grp, group: true, id: c.id });
      } else if (!c.parent || !chats.some((x: any) => x.id === c.parent)) {
        out.push({ key: c.id, id: c.id, href: `#/chat/${c.id}`, title: c.title, sub: c.parent ? `helper · ${c.model}` : c.model, updated: c.updated, running: c.running, active: chatId === c.id, helper: !!c.parent,
          helpers: chats.filter((x: any) => x.parent === c.id).length });
        // a lead chat's helper sub-chats come right under it
        for (const k of chats.filter((x: any) => x.parent === c.id))
          out.push({ key: k.id, id: k.id, href: `#/chat/${k.id}`, title: k.title, sub: `helper · ${k.model}`, updated: k.updated, running: k.running, active: chatId === k.id, helper: true });
      }
    }
    return out;
  }, [chats, grp, chatId]);

  const newChat = async () => {
    const usable = provs.filter((p: any) => p.usable);
    let last: any = {};
    try { last = JSON.parse(localStorage.getItem(LAST) || "{}"); } catch {}
    // The workbench is new (2026-12): switch it on once for people whose remembered chips predate it.
    if (Array.isArray(last.tools) && !last.tools.includes("workbench") && !localStorage.getItem("seclab.workbench-on")) {
      last.tools = [...last.tools, "workbench"];
    }
    localStorage.setItem("seclab.workbench-on", "1");
    const provider = usable.find((p: any) => p.id === last.provider)?.id || usable.find((p: any) => p.id === "anthropic")?.id || usable[0]?.id;
    if (!provider) return toast("Add a key under Models & keys first (or start Jan or Ollama for local models).", "error");
    let model = last.provider === provider && last.model ? last.model : provider === "anthropic" ? "claude-opus-5-5" : "";
    if (!model) {
      const r = await api(`/models?provider=${provider}`).catch(() => ({ models: [] }));
      model = r.models?.[0];
      if (!model) return toast("No models listed for that provider.", "error");
    }
    try {
      const r = await api("/chats/new", { body: { provider, model, effort: last.effort || (provider === "anthropic" ? "high" : ""), tools: last.tools } });
      await list.reload();
      location.hash = `#/chat/${r.id}`;
    } catch (e: any) { toast(e.message, "error"); }
  };

  const doDelete = async () => {
    const e = deleting;
    setDeleting(null);
    try {
      const r = await api(`/chats/${e.id}/delete`, { body: { group: !!e.group } });
      if (e.active || (r.deleted || []).includes(chatId)) location.hash = "#/chat";
      await list.reload();
      toast("Chat deleted.");
    } catch (err: any) { toast(err.message, "error"); }
  };

  return (
    <div className={`chat-shell ${showList ? "list-open" : ""} ${chatId || grp ? "" : "no-chat"}`}>
      <div className="chat-list card">
        <div className="card-head">
          <h3>Chats</h3>
          <div className="row right" style={{ gap: 4 }}>
            <button className="btn ghost sm mobile-only" title="Close" onClick={() => setShowList(false)}><X size={13} /></button>
            <button className="btn sm" title="Ask several models side by side" onClick={() => setComparing(true)}><Columns2 size={13} /></button>
            <button className="btn primary sm" onClick={newChat}><MessageSquarePlus size={13} /> New</button>
          </div>
        </div>
        <div className="col" style={{ gap: 2, padding: 6, overflow: "auto" }}>
          {entries.length === 0 && <div className="muted small" style={{ padding: 10 }}>No chats in this project yet.</div>}
          {entries.map((e: any) => (
            <a key={e.key} href={e.href} onClick={() => setShowList(false)} className={`chat-item ${e.active ? "active" : ""} ${e.helper ? "helper" : ""}`}>
              <div className="ellipsis">{e.running && <Loader2 size={11} className="spin" color="var(--accent)" />} {e.group && <Columns2 size={11} className="muted" />} {e.title}</div>
              <div className="tiny faint ellipsis mono">{e.sub}{e.updated ? ` · ${fmtTime(e.updated)}` : ""}</div>
              {!e.running && (
                <button className="chat-del" title={e.group ? "Delete this comparison" : "Delete this chat"}
                  onClick={(ev) => { ev.preventDefault(); ev.stopPropagation(); setDeleting(e); }}><Trash2 size={13} /></button>
              )}
            </a>
          ))}
        </div>
      </div>

      {deleting && (
        <Modal title={deleting.group ? "Delete this comparison?" : "Delete this chat?"} onClose={() => setDeleting(null)}
          footer={<><button className="btn" onClick={() => setDeleting(null)}>Cancel</button>
            <button className="btn danger" onClick={doDelete}><Trash2 size={13} /> Delete</button></>}>
          <div><b>{deleting.title || "Untitled"}</b></div>
          <div className="small muted">
            {deleting.group ? "Every chat in this comparison" : "Its messages"}{deleting.helpers ? ` and its ${deleting.helpers} helper sub-chat${deleting.helpers === 1 ? "" : "s"}` : ""} will
            be deleted for good. Findings, files and the Timeline record stay.
          </div>
        </Modal>
      )}

      <div className="chat-main card">
        <div className="mobile-bar">
          <button className="btn sm" onClick={() => setShowList(true)}><List size={13} /> Chats</button>
          <span className="ellipsis small grow">{chats.find((c: any) => c.id === chatId)?.title || ""}</span>
        </div>
        {grp && groupIds.length > 0 ? (
          <GroupChat key={grp} grp={grp} ids={groupIds} onChanged={list.reload} />
        ) : chatId ? (
          <SingleChat key={chatId} id={chatId} providers={provs} onChanged={list.reload} />
        ) : (
          <Empty icon={<MessageSquarePlus size={24} className="muted" />} title="Start a chat in this project">
            Every message, attachment, tool call and result is kept with the project, and shows up in the Timeline.
            <div className="mt row" style={{ justifyContent: "center" }}>
              <button className="btn primary" onClick={newChat}>New chat</button>
              <button className="btn" onClick={() => setComparing(true)}><Columns2 size={13} /> Side by side</button>
              <a className="btn" href="#/settings">Models & keys</a>
            </div>
          </Empty>
        )}
      </div>
      {comparing && <CompareDialog providers={provs} onClose={() => setComparing(false)} onCreated={async (g) => { setComparing(false); await list.reload(); location.hash = `#/chat/group/${g}`; }} />}
    </div>
  );
}
