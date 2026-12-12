export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Opts = { method?: string; body?: unknown; form?: FormData };

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = { "X-ScopeLab": "1" };
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(`/api${path}`, { method, headers, body, credentials: "same-origin" });
  let data: any = null;
  const text = await res.text();
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: text };
  }
  if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("scopelab:signedout"));
  if (!res.ok) throw new ApiError(data?.error || `${res.status} ${res.statusText}`, res.status);
  return data as T;
}

export const SEVERITIES = ["critical", "high", "medium", "low", "info"] as const;
export const STATUSES = ["suspected", "confirmed", "false_positive", "fixed", "accepted"] as const;

export function fmtBytes(n?: number | null): string {
  if (n == null) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v < 10 && i ? v.toFixed(1) : Math.round(v)} ${u[i]}`;
}

export function fmtTime(ts?: string | null, withDate = true): string {
  if (!ts) return "";
  const d = new Date(ts);
  if (isNaN(d.getTime())) return ts;
  const iso = d.toISOString();
  return withDate ? `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z` : `${iso.slice(11, 19)}Z`;
}

export function ago(ts?: string | null): string {
  if (!ts) return "";
  const s = (Date.now() - new Date(ts).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/** This lab, from /api/config (loaded once after sign-in): its folder on the computer, the optional parts that are
 *  on (agents, ghidra, librechat) and the tool sources that aren't part of it, with the reason. */
export const site: { hostDir: string; profiles: string[]; off: Record<string, string> } = { hostDir: "", profiles: [], off: {} };

export async function loadSite(): Promise<void> {
  try {
    const c = await api("/config");
    site.hostDir = c?.host_dir || "";
    site.profiles = c?.profiles || [];
    site.off = c?.off || {};
  } catch {
    /* keep the defaults: the page still works, paths read <ScopeLab folder> */
  }
}

/** A path in the ScopeLab folder as it is on the computer, e.g. pcPath("evidence/x.txt") ->
 *  C:\Users\you\ScopeLab\workspace\evidence\x.txt; top "" for the folder itself. */
export function pcPath(rel: string, top = "workspace"): string {
  const win = /^[A-Za-z]:|^\\\\/.test(site.hostDir);
  const sep = win ? "\\" : "/";
  const base = site.hostDir ? site.hostDir.replace(/[\\/]+/g, sep) : "<ScopeLab folder>";
  const tail = [top, ...rel.split(/[\\/]+/)].filter(Boolean).join(sep);
  return tail ? base + sep + tail : base;
}
