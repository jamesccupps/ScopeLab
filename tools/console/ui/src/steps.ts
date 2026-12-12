/* Plain-words summaries of a model's tool steps, for the chat: what it did, where, and the gist of the result. */

const SOURCES: Record<string, string> = {
  kali: "Kali (PC)", "kali-lan": "LAN worker", team: "Helpers", findings: "Findings", web: "Web", ghidra: "Ghidra",
  sandbox: "Sandbox", burp: "Burp", exa: "Exa", workspace: "Workspace", workbench: "Workbench",
};

/** A tool name from any model (console "src__tool", Claude Code "mcp__scopelab-src__tool", Claude Code's own tools,
 * Antigravity's) as a source label and a bare tool name. */
export function normTool(name: string): { src: string; tool: string; hidden: boolean } {
  let n = name || "";
  let m = n.match(/^mcp__(?:scopelab|seclab)-([a-z-]+)__(.+)$/);  // seclab-: chats from before the rename
  if (m) return { src: SOURCES[m[1]] || m[1], tool: m[2], hidden: false };
  m = n.match(/^mcp__([^_]+)__(.+)$/);
  if (m) return { src: m[1], tool: m[2], hidden: false };
  m = n.match(/^([a-z-]+)__(.+)$/);
  if (m && SOURCES[m[1]]) return { src: SOURCES[m[1]], tool: m[2], hidden: false };
  // Claude Code's and Antigravity's own tools run in the agent's locked container
  return { src: "agent", tool: n, hidden: n === "ToolSearch" };
}

const base = (p: any) => String(p || "").split(/[\\/]/).filter(Boolean).pop() || String(p || "");
const cut = (s: any, n = 90) => { const t = String(s ?? "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n - 1) + "…" : t; };
const host = (u: any) => { try { const x = new URL(String(u)); return x.host + (x.pathname !== "/" ? x.pathname : ""); } catch { return String(u || ""); } };
export const human = (t: string) => t.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

export function stepSummary(name: string, args: any): string {
  const { tool } = normTool(name);
  const a = args || {};
  switch (tool) {
    // Kali
    case "run_command": case "Bash": case "run": {
      if (a.description) return cut(a.description, 100);
      const cmd = String(a.command ?? a.CommandLine ?? "").replace(/^\s*cd\s+[^&;\n]+(?:&&|;)\s*/, "");
      return `Ran: ${cut(cmd, 100)}`;
    }
    case "nmap_scan": return `nmap ${a.profile || "standard"} scan of ${[].concat(a.targets || []).join(", ")}${a.ports ? ` (ports ${cut(a.ports, 40)})` : ""}`;
    case "web_probe": return `Looked at the web service at ${host(a.url)}`;
    case "web_scan": return `Web vulnerability scan of ${host(a.url)}`;
    case "content_discovery": return `Looked for hidden paths on ${host(a.url)}`;
    case "tls_scan": return `Checked TLS on ${a.host}${a.port ? `:${a.port}` : ""}`;
    case "sql_injection_test": return `SQL injection test of ${host(a.url)}`;
    case "exploit_search": return `Searched Exploit-DB for "${cut(a.query, 60)}"`;
    case "pcap_analyze": return `Read the capture ${base(a.path)}${a.view ? ` (${a.view})` : ""}`;
    case "file_triage": return `Looked at the file ${base(a.path)}`;
    case "firmware_extract": return `Unpacked the firmware ${base(a.path)}`;
    case "device_shell": return `${(a.protocol || "telnet").toUpperCase()} to ${a.host}: ${[].concat(a.commands || []).length} command(s)`;
    case "passive_discover": return `Listened to the network for ${a.seconds || 60} s${a.interface ? ` on ${a.interface}` : ""}`;
    case "discover": return `Asked the network who's there${a.interface ? ` (${a.interface})` : ""}`;
    case "relay_start": return `Relay: ${a.device}'s traffic to ${a.upstream}`;
    case "job_status": return `Checked job ${a.job_id}`;
    case "job_list": return "Listed the jobs";
    case "job_cancel": return `Stopped job ${a.job_id}`;
    case "scope_show": return "Checked the scope";
    case "audit_recent": return "Read the audit log";
    // findings
    case "project_current": return "Checked the project";
    case "project_set": return `Switched to the project ${a.name}`;
    case "record_finding": return `Recorded a finding: ${cut(a.title, 80)}${a.severity ? ` (${a.severity})` : ""}`;
    case "update_finding": return `Updated finding #${a.finding_id ?? a.id}${a.status ? ` (${a.status})` : ""}`;
    case "add_note": return `Noted: ${cut(a.text, 80)}`;
    case "record_service": return `Recorded the service ${a.address}:${a.port}${a.protocol && a.protocol !== "tcp" ? "/" + a.protocol : ""}`;
    case "record_asset": return `Recorded the device ${a.address}`;
    case "import_nmap": return `Imported the scan ${base(a.path)}`;
    case "scope_request": return `Asked you to allow ${a.value}${a.device ? ` for ${a.device}` : ""} (${a.kind})`;
    case "handoff_prompt": return "Wrote a hand-off for another model";
    // web
    case "web_search": case "WebSearch": return `Searched the web: "${cut(a.query, 70)}"`;
    case "web_read": case "WebFetch": return `Read ${cut(host(a.url), 80)}`;
    case "web_download": return `Downloaded ${base(a.url)}`;
    case "vendor_request": return `${(a.method || "GET").toUpperCase()} ${cut(host(a.url), 80)} (your vendor account)`;
    // helpers
    case "delegate": return `Handed a sub-task to ${a.model || "a helper"}: ${cut(a.task, 80)}`;
    case "ask": return `Asked ${String(a.model || "an API model").split(":").pop()} ${[].concat(a.questions || []).length} quick question(s)`;
    // the agents' own tools
    case "Read": case "read_file": return `Read ${base(a.file_path ?? a.Path ?? a.path)}`;
    case "Write": case "write_to_file": return `Wrote ${base(a.file_path ?? a.TargetFile ?? a.path)}`;
    case "Edit": case "MultiEdit": return `Edited ${base(a.file_path)}`;
    case "Grep": return `Searched files for "${cut(a.pattern, 50)}"`;
    case "Glob": return `Listed files ${cut(a.pattern, 50)}`;
    case "TodoWrite": return "Updated its task list";
    case "Task": case "Agent": return `Started a helper: ${cut(a.description ?? a.prompt, 70)}`;
    case "ToolSearch": return "Loaded tools";
    case "list": return `Listed ${a.path || "/workspace"}`;
    case "read": return `Read ${base(a.path)}`;
    case "write": return `Wrote ${base(a.path)}`;
    // the workbench
    case "python": {
      const lines = String(a.code ?? "").split("\n");
      const note = lines.find((l) => /^\s*#\s*\S/.test(l));
      return `Ran Python (${lines.length} line${lines.length === 1 ? "" : "s"})${note ? `: ${cut(note.replace(/^\s*#\s*/, ""), 70)}` : ""}`;
    }
    case "write_file": return `${a.append ? "Added to" : "Wrote"} ${cut(a.path, 70)} (${String(a.content ?? "").length.toLocaleString()} characters)`;
  }
  const first = Object.entries(a).find(([, v]) => typeof v === "string" || typeof v === "number");
  return `${human(tool)}${first ? `: ${cut(first[1], 70)}` : ""}`;
}

export type Gist = { text: string; tone: "ok" | "warn" | "bad" | "muted" };

/** The gist of a step's result in a few words. */
export function resultGist(text: string, isError: boolean): Gist {
  const t = String(text || "").trim();
  if (!t) return { text: "", tone: "muted" };
  let m = t.match(/^REFUSED[^:]*:\s*([^\n]+?)(?:\.\s*$|\.\n|\n|$)/);
  if (m) return { text: `Refused: ${cut(m[1], 110)}`, tone: "warn" };
  m = t.match(/^Job [0-9a-f]{8} \(([^)]+)\) is still running after (\d+) s/);
  if (m) return { text: `still running after ${m[2]} s`, tone: "muted" };
  m = t.match(/^Job [0-9a-f]{8} \(([^)]+)\) finished: exit (-?\d+), (?:([^\n]+?), )?(\d+) s\./);
  if (m) {
    const open = [...t.matchAll(/^(\d+)\/(tcp|udp)\s+open(?:\|filtered)?\s+(\S+)?/gm)].map((x) => `${x[1]}/${x[2]}${x[3] ? " " + x[3] : ""}`);
    const extra = open.length ? ` · ${open.length} open: ${cut(open.join(", "), 80)}` : "";
    const exit = Number(m[2]);
    return { text: `exit ${exit}${m[3] ? ` (${m[3]})` : ""} · ${m[4]} s${extra}`, tone: exit === 0 ? "ok" : "warn" };
  }
  m = t.match(/(\d+) answers? from ([^ ]+) in ([\d.]+) s/);
  if (m) return { text: `${m[1]} answers in ${m[3]} s`, tone: "ok" };
  const first = t.split("\n").map((l) => l.trim()).find((l) => l && !l.startsWith("$ ") && !l.startsWith("#")) || "";
  return { text: cut(first, 120), tone: isError ? "bad" : "muted" };
}
