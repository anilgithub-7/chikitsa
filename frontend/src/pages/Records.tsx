import { useEffect, useState } from "react";
import {
  api, type Appointment, type Diagnosis, type Paged, type Prescription,
} from "../lib/api";
import { formatDate, formatDateTime, relative } from "../lib/format";
import { Empty, Page, StatusTag } from "../components/Page";

type Tab = "visits" | "diagnoses" | "prescriptions";

export default function Records() {
  const [tab, setTab] = useState<Tab>("visits");
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [diagnoses, setDiagnoses] = useState<Diagnosis[]>([]);
  const [prescriptions, setPrescriptions] = useState<Prescription[]>([]);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);

  function load() {
    Promise.all([
      api.get<Paged<Appointment>>("/api/appointments/"),
      api.get<Paged<Diagnosis>>("/api/diagnoses/"),
      api.get<Paged<Prescription>>("/api/prescriptions/"),
    ])
      .then(([a, d, p]) => {
        setAppointments(a.results); setDiagnoses(d.results); setPrescriptions(p.results);
      })
      .catch((e) => setError(e.message));
  }

  useEffect(load, []);

  async function cancel(id: number) {
    setBusyId(id);
    setError("");
    try {
      await api.post(`/api/appointments/${id}/cancel/`);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not cancel.");
    } finally {
      setBusyId(null);
    }
  }

  const tabs: [Tab, string, number][] = [
    ["visits", "Visits", appointments.length],
    ["diagnoses", "Diagnoses", diagnoses.length],
    ["prescriptions", "Prescriptions", prescriptions.length],
  ];

  return (
    <Page title="My records" note="Everything a clinician has recorded for you">
      {error && <div className="notice notice-stop">{error}</div>}

      <div style={{ display: "flex", gap: 2, marginBottom: 14 }}>
        {tabs.map(([key, label, count]) => (
          <button
            key={key}
            className={`btn ${tab === key ? "" : "btn-quiet"}`}
            onClick={() => setTab(key)}
          >
            {label}
            <span style={{ color: "var(--ink-faint)", fontVariantNumeric: "tabular-nums" }}>
              {count}
            </span>
          </button>
        ))}
      </div>

      <section className="panel">
        {tab === "visits" && (
          appointments.length === 0
            ? <Empty title="No visits on record" />
            : (
              <table>
                <thead>
                  <tr><th>When</th><th>Doctor</th><th>Reason</th><th>Status</th><th /></tr>
                </thead>
                <tbody>
                  {appointments.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="cell-strong">{formatDateTime(a.scheduled_for)}</div>
                        <div className="cell-sub">{relative(a.scheduled_for)}</div>
                      </td>
                      <td>
                        <div className="cell-strong">{a.doctor_name}</div>
                        <div className="cell-sub">{a.specialty} · {a.hospital_name}</div>
                      </td>
                      <td className="cell-sub">{a.reason || "--"}</td>
                      <td><StatusTag status={a.status} /></td>
                      <td style={{ textAlign: "right" }}>
                        {a.status === "scheduled" && (
                          <button className="btn btn-quiet" disabled={busyId === a.id}
                                  onClick={() => void cancel(a.id)}>
                            {busyId === a.id ? "Cancelling..." : "Cancel"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
        )}

        {tab === "diagnoses" && (
          diagnoses.length === 0
            ? <Empty title="No diagnoses on record" />
            : (
              <table>
                <thead>
                  <tr><th>Condition</th><th>ICD-10</th><th>Recorded by</th><th>Date</th><th>Notes</th></tr>
                </thead>
                <tbody>
                  {diagnoses.map((d) => (
                    <tr key={d.id}>
                      <td className="cell-strong">{d.disease_name}</td>
                      <td><span className="tag">{d.icd10_code || "--"}</span></td>
                      <td>{d.doctor_name}</td>
                      <td className="cell-sub">{formatDate(d.recorded_at)}</td>
                      <td className="cell-sub">{d.notes || "--"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
        )}

        {tab === "prescriptions" && (
          prescriptions.length === 0
            ? <Empty title="No prescriptions on record" />
            : (
              <table>
                <thead>
                  <tr><th>Medicine</th><th>Dosage</th><th className="num">Days</th><th>For</th></tr>
                </thead>
                <tbody>
                  {prescriptions.map((p) => (
                    <tr key={p.id}>
                      <td className="cell-strong">{p.medicine_name}</td>
                      <td>{p.dosage}</td>
                      <td className="num">{p.duration_days}</td>
                      <td className="cell-sub">{p.for_condition}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
        )}
      </section>

      <p style={{ marginTop: 12, fontSize: 12.5, color: "var(--ink-faint)" }}>
        This is a record of what a clinician entered. It is not advice, and the
        assistant will not change a prescription.
      </p>
    </Page>
  );
}
