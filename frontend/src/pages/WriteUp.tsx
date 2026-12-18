import { useEffect, useState } from "react";
import {
  api, ApiError, type Appointment, type Diagnosis, type Disease,
  type Medicine, type Paged, type Prescription,
} from "../lib/api";
import { Modal, Notice, Pill } from "../components/ui";
import { Stepper, useToast } from "../components/feedback";
import { IconNotes, IconPill, IconPlus, IconTrash } from "../components/icons";

/**
 * Record a diagnosis for one visit, then prescribe against that diagnosis.
 *
 * Note what the form never asks for: a patient. The patient is whoever the
 * referenced appointment belongs to, resolved server-side from a scoped
 * select. There is no field here a mistake could put the wrong name into,
 * which is the same reason no agent tool takes a patient id.
 */
export function WriteUpDialog(
  { appointment, onClose, onDone }:
  { appointment: Appointment; onClose: () => void; onDone: () => void },
) {
  const [diseases, setDiseases] = useState<Disease[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);

  const [disease, setDisease] = useState("");
  const [notes, setNotes] = useState(appointment.visit_notes ?? "");
  const [diagnosis, setDiagnosis] = useState<Diagnosis | null>(null);

  const [medicine, setMedicine] = useState("");
  const [dosage, setDosage] = useState("");
  const [days, setDays] = useState("7");
  const [written, setWritten] = useState<Prescription[]>([]);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();

  useEffect(() => {
    Promise.all([
      api.get<Paged<Disease>>("/api/diseases/?limit=100"),
      api.get<Paged<Medicine>>("/api/medicines/?limit=100"),
    ])
      .then(([d, m]) => { setDiseases(d.results); setMedicines(m.results); })
      .catch(() => setError("Could not load the reference lists."));
  }, []);

  const chosen = diseases.find((d) => String(d.id) === disease);

  async function recordDiagnosis() {
    if (!disease) return;
    setBusy(true); setError("");
    try {
      const created = await api.post<Diagnosis>("/api/diagnoses/", {
        appointment: appointment.id,
        disease: Number(disease),
        notes,
      });
      setDiagnosis(created);
      toast.ok("Diagnosis recorded", `${created.disease_name} for ${appointment.patient_name}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not record that.");
    } finally {
      setBusy(false);
    }
  }

  async function prescribe() {
    if (!diagnosis || !medicine || !dosage.trim()) return;
    setBusy(true); setError("");
    try {
      const created = await api.post<Prescription>("/api/prescriptions/", {
        diagnosis: diagnosis.id,
        medicine: Number(medicine),
        dosage: dosage.trim(),
        duration_days: Number(days),
      });
      setWritten((w) => [...w, created]);
      toast.ok("Prescribed", `${created.medicine_name} · ${created.duration_days} days`);
      setMedicine(""); setDosage(""); setDays("7");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not prescribe that.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: number) {
    setBusy(true); setError("");
    try {
      await api.del(`/api/prescriptions/${id}/`);
      setWritten((w) => w.filter((p) => p.id !== id));
      toast.info("Prescription removed");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not remove that.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      wide
      title={`Write up — ${appointment.patient_name}`}
      icon={<IconNotes />}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose} disabled={busy}>
            {diagnosis ? "Close" : "Cancel"}
          </button>
          {!diagnosis ? (
            <button className="btn btn-primary" disabled={busy || !disease}
                    onClick={() => void recordDiagnosis()}>
              {busy ? "Recording..." : "Record diagnosis"}
            </button>
          ) : (
            <button className="btn btn-primary" onClick={onDone}>Done</button>
          )}
        </>
      }
    >
      <Stepper steps={["Diagnosis", "Prescribe"]} current={diagnosis ? 1 : 0} />

      <Notice tone="danger">{error}</Notice>

      {!diagnosis ? (
        <>
          <div className="field">
            <label htmlFor="disease">Condition</label>
            <select id="disease" value={disease} onChange={(e) => setDisease(e.target.value)}>
              <option value="">Choose a condition</option>
              {diseases.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}{d.icd10_code ? ` — ${d.icd10_code}` : ""}
                </option>
              ))}
            </select>
            {chosen?.typical_symptoms && (
              <div className="field-hint">Typically: {chosen.typical_symptoms}</div>
            )}
          </div>

          <div className="field">
            <label htmlFor="notes">Visit notes</label>
            <textarea
              id="notes" rows={4} value={notes}
              placeholder="What was observed, and what was advised."
              onChange={(e) => setNotes(e.target.value)}
            />
            <div className="field-hint">
              Visible to the patient in their records. Not advice, and the
              assistant will never change it.
            </div>
          </div>

          <Notice tone="info">
            One diagnosis per visit. If this visit already has one, the server
            answers 409 rather than quietly adding a second.
          </Notice>
        </>
      ) : (
        <>
          <Notice tone="ok">
            Recorded <strong>{diagnosis.disease_name}</strong>
            {diagnosis.icd10_code ? ` (${diagnosis.icd10_code})` : ""} for{" "}
            {appointment.patient_name}.
          </Notice>

          <h3 style={{ marginBottom: 10 }}>Prescribe</h3>

          {written.length > 0 && (
            <div className="panel" style={{ marginBottom: 14 }}>
              <table>
                <tbody>
                  {written.map((p) => (
                    <tr key={p.id}>
                      <td className="cell-strong">{p.medicine_name}</td>
                      <td>{p.dosage}</td>
                      <td className="num">{p.duration_days} d</td>
                      <td className="right">
                        <button className="btn btn-sm btn-quiet" disabled={busy}
                                aria-label={`Remove ${p.medicine_name}`}
                                onClick={() => void remove(p.id)}>
                          <IconTrash />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="field">
            <label htmlFor="medicine">Medicine</label>
            <select id="medicine" value={medicine} onChange={(e) => setMedicine(e.target.value)}>
              <option value="">Choose a medicine</option>
              {medicines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}{m.strength ? ` ${m.strength}` : ""}
                  {m.form ? ` (${m.form})` : ""}
                </option>
              ))}
            </select>
          </div>

          <div className="field-row">
            <div className="field" style={{ flex: 1, minWidth: 200 }}>
              <label htmlFor="dosage">Dosage</label>
              <input id="dosage" value={dosage} placeholder="One tablet twice daily, after food"
                     onChange={(e) => setDosage(e.target.value)} />
            </div>
            <div className="field" style={{ width: 110 }}>
              <label htmlFor="days">Days</label>
              <input id="days" type="number" min={1} max={365} value={days}
                     onChange={(e) => setDays(e.target.value)} />
            </div>
            <button className="btn btn-primary"
                    disabled={busy || !medicine || !dosage.trim()}
                    onClick={() => void prescribe()}>
              <IconPlus />Add
            </button>
          </div>

          <div className="footnote">
            <IconPill />
            <span>
              Duration is capped at 365 days server-side. An unbounded integer
              here is a data-entry hazard with a clinical consequence, not just
              a wide column — <Pill mono>422</Pill> rather than a 4,000-day
              course.
            </span>
          </div>
        </>
      )}
    </Modal>
  );
}
