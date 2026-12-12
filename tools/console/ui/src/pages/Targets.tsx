import { useState } from "react";
import { Ban, Clock, Crosshair, ShieldCheck, Trash2 } from "lucide-react";
import { api, fmtTime } from "../api";
import { Empty, ErrorLine, PageHead, useData, useToast } from "../ui";

/** Temporary allowances: targets for a while, or names that may only appear in commands. They end by themselves. */
function TempCard({ items, onChanged }: { items: any[]; onChanged: () => void }) {
  const toast = useToast();
  const [value, setValue] = useState("");
  const [kind, setKind] = useState("name");
  const [minutes, setMinutes] = useState(60);
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [device, setDevice] = useState("");
  const add = async () => {
    try {
      await api("/scope/temp/add", { body: { value, kind, minutes, reason, confirm, device } });
      toast(`Allowed ${value} for ${minutes} min`);
      setValue(""); setReason(""); setConfirm(false); setDevice("");
      onChanged();
    } catch (e: any) { toast(e.message, "error"); }
  };
  const end = async (e: any) => {
    try { await api("/scope/temp/remove", { body: { id: e.id } }); toast(`Ended ${e.value}`); onChanged(); }
    catch (err: any) { toast(err.message, "error"); }
  };
  return (
    <div className="card">
      <div className="card-head"><Clock size={15} className="muted" /><h3>Temporary</h3>
        <span className="muted small">ends by itself; models ask for these and you approve on the card at the top</span></div>
      <div className="card-body col small" style={{ gap: 8 }}>
        {items.length === 0 && <div className="muted">Nothing temporary right now.</div>}
        {items.map((e) => (
          <div key={e.id} className="row wrap" style={{ gap: 8 }}>
            {e.kind === "relay" ? <span><span className="mono">{e.device}</span> to <span className="mono">{e.value}</span></span> : <span className="mono">{e.value}</span>}
            <span className="pill">{e.kind === "name" ? "name only" : e.kind === "relay" ? "relay" : e.kind === "client" ? "vendor client use" : "target"}</span>
            <span className="muted">{e.minutes_left} min left</span>
            {e.reason && <span className="muted ellipsis" style={{ maxWidth: 360 }} title={e.reason}>{e.reason}</span>}
            <button className="btn ghost sm right" onClick={() => end(e)}><Trash2 size={12} /> End now</button>
          </div>
        ))}
        <div className="row wrap mt" style={{ gap: 6 }}>
          <input className="input mono" style={{ width: 220 }} placeholder={kind === "relay" ? "upstream host:port" : kind === "client" ? "vendor host, e.g. wap.tplinkcloud.com" : "address or host name"} value={value} onChange={(e) => setValue(e.target.value)} />
          <select className="select" style={{ width: 150 }} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="name">name only (never contacted)</option>
            <option value="target">target</option>
            <option value="relay">relay a device's traffic</option>
            <option value="client">vendor client use (HTTPS)</option>
          </select>
          {kind === "relay" && <input className="input mono" style={{ width: 150 }} placeholder="device IP (in scope)" value={device} onChange={(e) => setDevice(e.target.value)} />}
          <select className="select" style={{ width: 90 }} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {[15, 30, 60, 120, 240, 480].map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}
          </select>
          <input className="input" style={{ flex: 1, minWidth: 160 }} placeholder="why (shown in the Timeline)" value={reason} onChange={(e) => setReason(e.target.value)} />
          {kind === "target" && <label className="row small" style={{ gap: 4 }}><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> mine or authorized</label>}
          <button className="btn sm" disabled={!value.trim() || (kind === "target" && !confirm) || (kind === "relay" && !device.trim())} onClick={add}>Allow</button>
        </div>
      </div>
    </div>
  );
}

function EntryTable({ items, exclude, onRemove }: { items: any[]; exclude: boolean; onRemove: (t: string) => void }) {
  if (!items.length)
    return exclude ? (
      <div className="muted small card-body">No exclusions.</div>
    ) : (
      <Empty icon={<Crosshair size={22} className="muted" />} title="No authorized targets">
        Nothing can be scanned until you add one. Add only systems you own or have written permission to test.
      </Empty>
    );
  return (
    <table className="t">
      <thead>
        <tr><th>Target</th>{!exclude && <th>Authorization</th>}<th>Until</th><th>State</th><th>Added</th><th /></tr>
      </thead>
      <tbody>
        {items.map((e) => (
          <tr key={e.target}>
            <td>
              <div className="mono">{e.target}{e.kind === "mac" && <span className="pill" style={{ marginLeft: 6 }}>device by MAC</span>}</div>
              {e.kind === "pinned" && <div className="tiny muted mono">pinned to {e.mac || "?"}</div>}
              {e.resolves_to?.length > 0 && <div className="tiny muted mono">→ {e.resolves_to.join(", ")}</div>}
            </td>
            {!exclude && <td className="small">{e.note || <span className="faint">-</span>}</td>}
            <td className="small mono">{e.until || <span className="faint">-</span>}</td>
            <td>
              <span className={`pill ${e.state === "active" ? (e.problem ? "warn" : "ok") : e.state === "expired" ? "" : "bad"}`}>{e.state}</span>
              {e.problem && <div className="tiny muted">{e.problem}</div>}
            </td>
            <td className="tiny muted">{e.added ? fmtTime(e.added) : "by hand"}<div>{e.added_by}</div></td>
            <td style={{ width: 40 }}>
              <button className="btn ghost sm" title="Remove" onClick={() => onRemove(e.target)}><Trash2 size={14} /></button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Targets() {
  const { data, error, reload } = useData(() => api("/scope"), [], 15000);
  const toast = useToast();
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [until, setUntil] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [exclude, setExclude] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mac, setMac] = useState("");

  const add = async () => {
    setBusy(true);
    try {
      await api("/scope/add", { body: { target, note, until, exclude, confirm, mac: exclude ? "" : mac } });
      toast(`${exclude ? "Excluded" : "Authorized"} ${target}${mac && !exclude ? ` (pinned to ${mac})` : ""}. The firewall picks it up within a few seconds.`);
      setTarget(""); setNote(""); setUntil(""); setConfirm(false); setMac("");
      reload();
    } catch (e: any) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const remove = async (t: string, ex: boolean) => {
    if (!window.confirm(`Remove ${t} from the ${ex ? "exclusions" : "authorized targets"}?`)) return;
    try {
      await api("/scope/remove", { body: { target: t, exclude: ex } });
      toast(`Removed ${t}`);
      reload();
    } catch (e: any) {
      toast(e.message, "error");
    }
  };
  const walls: [string, any][] = [["Firewall in the Kali container (PC)", data?.kali], ...Object.entries(data?.workers || {}).map(([n, w]) => [`Firewall on the ${n === "lan" ? "LAN" : n} worker`, w] as [string, any])];
  return (
    <>
      <PageHead title="Targets" sub={<>The only systems the Kali tools can touch. Stored in <span className="mono">{data?.file}</span>; models can read it but never change it.</>} />
      <ErrorLine error={error} />
      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1fr) 340px" }}>
        <div className="col" style={{ gap: 14 }}>
          <div className="card">
            <div className="card-head"><ShieldCheck size={15} color="var(--accent)" /><h3>Authorized targets</h3></div>
            <div className="table-wrap"><EntryTable items={data?.targets || []} exclude={false} onRemove={(t) => remove(t, false)} /></div>
          </div>
          <div className="card">
            <div className="card-head"><Ban size={15} color="var(--amber)" /><h3>Never touch</h3><span className="muted small">exclusions win over targets</span></div>
            <div className="table-wrap"><EntryTable items={data?.exclude || []} exclude onRemove={(t) => remove(t, true)} /></div>
          </div>
          <TempCard items={data?.temporary || []} onChanged={reload} />
        </div>

        <div className="col" style={{ gap: 14 }}>
          <div className="card">
            <div className="card-head"><h3>{exclude ? "Add an exclusion" : "Authorize a target"}</h3>
              <div className="seg right">
                <button className={!exclude ? "on" : ""} onClick={() => setExclude(false)}>Target</button>
                <button className={exclude ? "on" : ""} onClick={() => setExclude(true)}>Exclusion</button>
              </div>
            </div>
            <div className="card-body col" style={{ gap: 12 }}>
              <div className="field"><label>IP, network (CIDR), host name, URL or a device's MAC</label>
                <input className="input mono" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="192.168.50.20, 192.168.50.0/24 or 02:00:00:aa:bb:cc" /></div>
              {!exclude && (
                <>
                  <div className="field"><label>Device MAC (optional): only while this device has the address</label>
                    <input className="input mono" value={mac} onChange={(e) => setMac(e.target.value)} placeholder="02:00:00:aa:bb:cc" /></div>
                  <div className="field"><label>Authorization (why you may test it)</label>
                    <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="my own device / client X, signed scope 2026-12" /></div>
                  <div className="field"><label>Ends on (optional)</label>
                    <input className="input" type="date" value={until} onChange={(e) => setUntil(e.target.value)} /></div>
                  <label className="check small">
                    <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
                    I own this target or have written permission to test it.
                  </label>
                </>
              )}
              {exclude && (
                <div className="field"><label>Note (optional)</label>
                  <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="the router; a neighbour's device" /></div>
              )}
              <button className="btn primary" disabled={busy || !target.trim() || (!exclude && (!note.trim() || !confirm))} onClick={add}>
                {exclude ? "Add exclusion" : "Authorize target"}
              </button>
            </div>
          </div>

          {walls.map(([title, k]) => {
            const fw = k?.firewall;
            return (
              <div className="card" key={title}>
                <div className="card-head"><h3>{title}</h3></div>
                <div className="card-body col small">
                  {!fw && <div className="callout bad">Kali tools unreachable: {k?.error || "no answer"}</div>}
                  {fw && (
                    <>
                      <div className="kv">
                        <div>Applied</div><div className="mono">{fmtTime(fw.applied_at)}</div>
                        <div>Allows</div><div className="mono">{fw.allowed?.length ? fw.allowed.join(", ") : <span className="muted">nothing beyond DNS</span>}</div>
                        <div>Blocks</div><div className="mono">{fw.excluded?.length ? fw.excluded.join(", ") : <span className="muted">everything else</span>}</div>
                        <div>DNS servers</div><div className="mono">{fw.dns_servers?.join(", ") || "-"}</div>
                      </div>
                      {(fw.warnings || []).map((w: string) => <div key={w} className="callout warn tiny">{w}</div>)}
                      {(fw.errors || []).map((w: string) => <div key={w} className="callout bad tiny">{w}</div>)}
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </>
  );
}
