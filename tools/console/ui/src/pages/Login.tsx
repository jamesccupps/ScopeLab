import { useState } from "react";
import { Lock, Shield } from "lucide-react";
import { api } from "../api";

export default function Login({ setup, onDone }: { setup: boolean; onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setError("");
    if (setup && pw !== pw2) return setError("The two passphrases don't match.");
    setBusy(true);
    try {
      await api(setup ? "/auth/setup" : "/auth/login", { body: { passphrase: pw } });
      onDone();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="login">
      <div className="card login-card col" style={{ gap: 16 }}>
        <div className="row" style={{ gap: 12 }}>
          <div className="brand-mark" style={{ width: 38, height: 38 }}><Shield size={20} /></div>
          <div>
            <div className="brand-name" style={{ fontSize: 17 }}>ScopeLab console</div>
            <div className="muted small">{setup ? "First run: choose a passphrase" : "Sign in to continue"}</div>
          </div>
        </div>
        {setup && (
          <div className="muted small">
            The console can authorize targets, so it's protected even though it's only reachable from this PC.
            Use at least 10 characters. It isn't stored anywhere you can read back.
          </div>
        )}
        <div className="field">
          <label>Passphrase</label>
          <input className="input" type="password" autoFocus value={pw} onChange={(e) => setPw(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && (!setup || pw2) && submit()} />
        </div>
        {setup && (
          <div className="field">
            <label>Again</label>
            <input className="input" type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} />
          </div>
        )}
        {error && <div className="callout bad small">{error}</div>}
        <button className="btn primary" style={{ justifyContent: "center" }} disabled={busy || !pw} onClick={submit}>
          <Lock size={14} /> {setup ? "Set passphrase" : "Sign in"}
        </button>
      </div>
    </div>
  );
}
