import { useEffect, useState } from "react";
import { useAuth } from "../lib/auth";
import { api, ApiError, type Paged } from "../lib/api";
import {
  IconLock, IconPatients, IconShield, IconStethoscope, IconTool,
} from "../components/icons";

type Side = "patient" | "clinician";
type Mode = "in" | "up";

interface Clinic { id: number; name: string; city: string }

/**
 * Two sides, because the two roles join the system differently.
 *
 * A patient signs themselves up. A clinician cannot: the doctor role is read
 * access to other people's medical records, so a self-asserted role would
 * hand every patient's history to anyone who can POST JSON. The clinician
 * side therefore asks for an access code the clinic issues out of band, and
 * `role` is still set server-side and never read from the request — on both
 * routes.
 *
 * Signing *in* is one endpoint for everyone: the role comes from the database,
 * so the chosen side only changes what this page says and which form it
 * shows. Picking "clinician" does not grant anything.
 */
export default function SignIn() {
  const { signIn, signUp } = useAuth();
  const [side, setSide] = useState<Side>("patient");
  const [mode, setMode] = useState<Mode>("in");
  const [clinics, setClinics] = useState<Clinic[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const [form, setForm] = useState({
    username: "", password: "", first_name: "", last_name: "",
    email: "", phone: "", blood_group: "",
    access_code: "", hospital_id: "", specialty: "", license_no: "",
    consultation_fee: "1000",
  });

  const set = (key: string) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      setForm({ ...form, [key]: e.target.value });

  useEffect(() => {
    if (side !== "clinician" || mode !== "up" || clinics.length) return;
    api.get<Paged<Clinic>>("/api/auth/clinics/")
      .then((p) => setClinics(p.results))
      .catch(() => setError("Could not load the clinic list."));
  }, [side, mode, clinics.length]);

  function switchSide(next: Side) {
    setSide(next);
    setError("");
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "in") {
        await signIn(form.username, form.password);
      } else if (side === "patient") {
        await signUp({
          username: form.username, password: form.password,
          first_name: form.first_name, last_name: form.last_name,
          email: form.email, phone: form.phone,
          blood_group: form.blood_group,
        });
      } else {
        await signUp({
          username: form.username, password: form.password,
          first_name: form.first_name, last_name: form.last_name,
          email: form.email, phone: form.phone,
          access_code: form.access_code,
          hospital_id: Number(form.hospital_id),
          specialty: form.specialty,
          license_no: form.license_no,
          consultation_fee: Number(form.consultation_fee),
        }, "/api/auth/register-clinician/");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  const clinician = side === "clinician";

  return (
    <div className="auth-page">
      <aside className={`auth-aside${clinician ? " is-clinician" : ""}`}>
        <div className="auth-brand">
          <div className="brand-mark">च</div>
          <div>
            <div className="brand-name">chikitsa</div>
            <div className="brand-sub">
              {clinician ? "Clinician workspace" : "Clinical records assistant"}
            </div>
          </div>
        </div>

        {clinician ? (
          <>
            <h1 key="h-doc" className="auth-fade">Work the queue, write the record.</h1>
            <div className="auth-points auth-fade">
              <div className="auth-point">
                <IconStethoscope />
                <div>
                  <div className="auth-point-title">One diagnosis per visit</div>
                  <div className="auth-point-text">
                    Confirm, complete, write up and prescribe from one queue.
                    A visit takes exactly one diagnosis, enforced in the
                    database rather than in the form.
                  </div>
                </div>
              </div>
              <div className="auth-point">
                <IconShield />
                <div>
                  <div className="auth-point-title">Your patients, and only yours</div>
                  <div className="auth-point-text">
                    A patient is reachable through an appointment with you.
                    There is no browse-everyone path, because the scope is a
                    <code> WHERE </code> clause rather than a check afterwards.
                  </div>
                </div>
              </div>
              <div className="auth-point">
                <IconTool />
                <div>
                  <div className="auth-point-title">The assistant proposes, you decide</div>
                  <div className="auth-point-text">
                    Ask it to complete a visit or record a diagnosis and it
                    hands back a proposal to approve. It never writes to a
                    record on its own.
                  </div>
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <h1 key="h-pat" className="auth-fade">Ask your records a question.</h1>
            <div className="auth-points auth-fade">
              <div className="auth-point">
                <IconLock />
                <div>
                  <div className="auth-point-title">Scoped in SQL, not in a prompt</div>
                  <div className="auth-point-text">
                    No tool takes a patient id. Which rows you can read is
                    decided by your session before any query runs, so a model
                    cannot be argued into widening it.
                  </div>
                </div>
              </div>
              <div className="auth-point">
                <IconShield />
                <div>
                  <div className="auth-point-title">It will not diagnose you</div>
                  <div className="auth-point-text">
                    It reads what a clinician wrote and can book or cancel an
                    appointment. Naming a condition is not something it has a
                    tool for.
                  </div>
                </div>
              </div>
              <div className="auth-point">
                <IconTool />
                <div>
                  <div className="auth-point-title">Every answer shows its working</div>
                  <div className="auth-point-text">
                    Each reply lists the lookups behind it, and an answer that
                    names someone the records never returned is withheld rather
                    than shown.
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </aside>

      <div className="auth-form-wrap">
        <form className="auth-form" onSubmit={(e) => void submit(e)}>
          <h2 style={{ fontSize: 19, marginBottom: 4 }}>
            {mode === "in"
              ? clinician ? "Clinician sign in" : "Sign in"
              : clinician ? "Register as a clinician" : "Create an account"}
          </h2>
          <p className="muted small" style={{ marginBottom: 18 }}>
            {mode === "in"
              ? "Your role comes from your account, not from this choice."
              : clinician
                ? "You will need the access code your clinic issued."
                : "Your own records, and an assistant that can read them."}
          </p>

          <div className="side-switch" role="group" aria-label="Who are you">
            <button type="button" className="side-option"
                    aria-pressed={side === "patient"}
                    onClick={() => switchSide("patient")}>
              <IconPatients />
              <span className="side-title">I'm a patient</span>
              <span className="side-note">My own appointments and records</span>
            </button>
            <button type="button" className="side-option"
                    aria-pressed={clinician}
                    onClick={() => switchSide("clinician")}>
              <IconStethoscope />
              <span className="side-title">I'm a clinician</span>
              <span className="side-note">My queue and my patients</span>
            </button>
          </div>

          {error && <div className="notice notice-danger"><div>{error}</div></div>}

          <div className="field">
            <label htmlFor="username">Username</label>
            <input id="username" value={form.username} onChange={set("username")}
                   autoComplete="username" required />
          </div>

          <div className="field">
            <label htmlFor="password">Password</label>
            <input id="password" type="password" value={form.password}
                   onChange={set("password")} required
                   autoComplete={mode === "in" ? "current-password" : "new-password"} />
            {mode === "up" && (
              <div className="field-hint">At least 10 characters.</div>
            )}
          </div>

          {mode === "up" && (
            <div className="auth-fade">
              <div className="field-row" style={{ marginBottom: 14 }}>
                <div className="field" style={{ flex: 1, minWidth: 130 }}>
                  <label htmlFor="first_name">First name</label>
                  <input id="first_name" value={form.first_name}
                         onChange={set("first_name")} required={clinician} />
                </div>
                <div className="field" style={{ flex: 1, minWidth: 130 }}>
                  <label htmlFor="last_name">Last name</label>
                  <input id="last_name" value={form.last_name}
                         onChange={set("last_name")} required={clinician} />
                </div>
              </div>

              {clinician ? (
                <>
                  <div className="field">
                    <label htmlFor="access_code">Clinic access code</label>
                    <input id="access_code" value={form.access_code}
                           onChange={set("access_code")} required />
                    <div className="field-hint">
                      Issued by the clinic. A clinician account reads other
                      people's records, so it is not something you can claim.
                    </div>
                  </div>
                  <div className="field">
                    <label htmlFor="hospital_id">Clinic</label>
                    <select id="hospital_id" value={form.hospital_id}
                            onChange={set("hospital_id")} required>
                      <option value="">Choose a clinic</option>
                      {clinics.map((c) => (
                        <option key={c.id} value={c.id}>{c.name} — {c.city}</option>
                      ))}
                    </select>
                  </div>
                  <div className="field-row" style={{ marginBottom: 14 }}>
                    <div className="field" style={{ flex: 1, minWidth: 150 }}>
                      <label htmlFor="specialty">Specialty</label>
                      <input id="specialty" value={form.specialty}
                             onChange={set("specialty")} placeholder="Pulmonology" required />
                    </div>
                    <div className="field" style={{ width: 120 }}>
                      <label htmlFor="consultation_fee">Fee (Rs)</label>
                      <input id="consultation_fee" type="number" min={0}
                             value={form.consultation_fee}
                             onChange={set("consultation_fee")} />
                    </div>
                  </div>
                  <div className="field">
                    <label htmlFor="license_no">Licence number</label>
                    <input id="license_no" value={form.license_no}
                           onChange={set("license_no")} placeholder="NMC-12345" required />
                  </div>
                </>
              ) : (
                <div className="field">
                  <label htmlFor="blood_group">Blood group</label>
                  <select id="blood_group" value={form.blood_group}
                          onChange={set("blood_group")}>
                    <option value="">Prefer not to say</option>
                    {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                      <option key={g} value={g}>{g}</option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          )}

          <button className="btn btn-primary" type="submit" disabled={busy}
                  style={{ width: "100%", padding: "9px 13px" }}>
            {busy
              ? "Working..."
              : mode === "in" ? "Sign in"
              : clinician ? "Register" : "Create account"}
          </button>

          <div className="auth-switch">
            {mode === "in" ? (
              <>
                {clinician ? "No clinician account yet?" : "No account yet?"}{" "}
                <button type="button" onClick={() => { setMode("up"); setError(""); }}>
                  {clinician ? "Register with a code" : "Create one"}
                </button>
              </>
            ) : (
              <>
                Already have an account?{" "}
                <button type="button" onClick={() => { setMode("in"); setError(""); }}>
                  Sign in
                </button>
              </>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
