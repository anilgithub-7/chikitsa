import { useState } from "react";
import { useAuth } from "../lib/auth";
import { ApiError } from "../lib/api";
import { IconLock, IconShield, IconTool } from "../components/icons";

export default function SignIn() {
  const { signIn, signUp } = useAuth();
  const [mode, setMode] = useState<"in" | "up">("in");
  const [form, setForm] = useState({
    username: "", password: "", first_name: "", last_name: "",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [key]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "in") {
        await signIn(form.username, form.password);
      } else {
        await signUp(form);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <aside className="auth-aside">
        <div className="brand">
          <div className="brand-mark">च</div>
          <div>
            <div className="brand-name">chikitsa</div>
            <div className="brand-sub">Clinical records assistant</div>
          </div>
        </div>
        <h1>Ask the records a question.</h1>
        <div className="auth-points">
          <div className="auth-point">
            <IconLock />
            <div>
              <div className="auth-point-title">Scoped in SQL, not in a prompt</div>
              <div className="auth-point-text">
                No tool takes a patient id. Which rows you can read is decided by
                your session before any query runs, so a model cannot be argued
                into widening it.
              </div>
            </div>
          </div>
          <div className="auth-point">
            <IconShield />
            <div>
              <div className="auth-point-title">Checked both ways, fails closed</div>
              <div className="auth-point-text">
                Your question and the answer are both classified. If the
                classifier can't be reached, nothing is shown -- and you're told
                that's our fault, not yours.
              </div>
            </div>
          </div>
          <div className="auth-point">
            <IconTool />
            <div>
              <div className="auth-point-title">Every lookup is shown</div>
              <div className="auth-point-text">
                Each answer lists the tools it called and how long they took. If
                it names someone the records didn't, the answer is withheld.
              </div>
            </div>
          </div>
        </div>
      </aside>

      <div className="auth-form-wrap">
        <form className="auth-form" onSubmit={submit}>
          <h2 style={{ marginBottom: 4 }}>
            {mode === "in" ? "Sign in" : "Create a patient account"}
          </h2>
          <p style={{ color: "var(--ink-faint)", fontSize: 13, marginBottom: 20 }}>
            {mode === "in"
              ? "Use the demo accounts from the README, or your own."
              : "Self-registration creates a patient account. Clinician accounts are made by an administrator."}
          </p>

          {error && <div className="notice notice-stop">{error}</div>}

          {mode === "up" && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <div className="field">
                <label htmlFor="first_name">First name</label>
                <input id="first_name" value={form.first_name} onChange={set("first_name")} />
              </div>
              <div className="field">
                <label htmlFor="last_name">Last name</label>
                <input id="last_name" value={form.last_name} onChange={set("last_name")} />
              </div>
            </div>
          )}

          <div className="field">
            <label htmlFor="username">Username</label>
            <input
              id="username" value={form.username} onChange={set("username")}
              autoComplete="username" required autoFocus
            />
          </div>

          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password" type="password" value={form.password} onChange={set("password")}
              autoComplete={mode === "in" ? "current-password" : "new-password"} required
            />
            {mode === "up" && (
              <span className="field-hint">At least 10 characters, and not a common one.</span>
            )}
          </div>

          <button className="btn btn-primary" style={{ width: "100%", justifyContent: "center" }}
                  disabled={busy}>
            {busy ? "Working..." : mode === "in" ? "Sign in" : "Create account"}
          </button>

          <div className="auth-switch">
            {mode === "in" ? "No account? " : "Already have one? "}
            <button type="button" onClick={() => { setMode(mode === "in" ? "up" : "in"); setError(""); }}>
              {mode === "in" ? "Register" : "Sign in"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
