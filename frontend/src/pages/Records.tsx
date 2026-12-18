import { useEffect, useState } from "react";
import {
  api, type Appointment, type Diagnosis, type Paged, type Prescription,
} from "../lib/api";
import { formatDate, formatDateTime, relative } from "../lib/format";
import { EmptyState, Notice, Page, Pill, StatusPill } from "../components/ui";
import { IconCalendar, IconNotes, IconPill, IconShield } from "../components/icons";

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
      <Notice tone="danger">{error}</Notice>

      <div className="segmented" role="group" aria-label="Record type"
           style={{ marginBottom: 16 }}>
        {tabs.map(([key, label, count]) => (
          <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>
            {label}<span className="count">{count}</span>
          </button>
        ))}
      </div>

      <section className="panel">
        {tab === "visits" && (
          appointments.length === 0
            ? <EmptyState icon={<IconCalendar />} title="No visits on record" />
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
                      <td><StatusPill status={a.status} /></td>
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
            ? <EmptyState icon={<IconNotes />} title="No diagnoses on record" />
            : (
              <table>
                <thead>
                  <tr><th>Condition</th><th>ICD-10</th><th>Recorded by</th><th>Date</th><th>Notes</th></tr>
                </thead>
                <tbody>
                  {diagnoses.map((d) => (
                    <tr key={d.id}>
                      <td className="cell-strong">{d.disease_name}</td>
                      <td><Pill mono>{d.icd10_code || "—"}</Pill></td>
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
            ? <EmptyState icon={<IconPill />} title="No prescriptions on record" />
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

      <div className="footnote">
        <IconShield />
        <span>
          This is a record of what a clinician entered. It is not advice, and
          the assistant will not change a prescription.
        </span>
      </div>
    </Page>
  );
}
