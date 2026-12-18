import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError, type Appointment, type PatientDetail as Chart } from "../lib/api";
import { formatDate, formatDateTime, relative } from "../lib/format";
import { ColumnChart, SegmentBar, type Part } from "../components/charts";
import {
  EmptyState, Modal, Notice, Page, Pill, Stat, StatusPill, Timeline,
  type TimelineItem,
} from "../components/ui";
import {
  IconBack, IconBan, IconCalendar, IconCheck, IconNotes, IconPill,
  IconStethoscope,
} from "../components/icons";
import { useToast } from "../components/feedback";
import { WriteUpDialog } from "./WriteUp";

export default function PatientDetail() {
  const { id } = useParams<{ id: string }>();
  const [chart, setChart] = useState<Chart | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [writingUp, setWritingUp] = useState<Appointment | null>(null);
  const [editingNotes, setEditingNotes] = useState<Appointment | null>(null);
  const toast = useToast();

  const load = useCallback(() => {
    if (!id) return;
    api.get<Chart>(`/api/patients/${id}/`)
      .then((c) => { setChart(c); setError(""); })
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : "Could not load this chart."))
      .finally(() => setLoading(false));
  }, [id]);

  useEffect(load, [load]);

  async function move(a: Appointment, action: "confirm" | "complete" | "no-show") {
    setBusyId(a.id);
    setError("");
    try {
      await api.post(`/api/appointments/${a.id}/${action}/`);
      toast.ok("Updated", `${a.patient_name} — ${action.replace("-", " ")}`);
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That move was refused.");
    } finally {
      setBusyId(null);
    }
  }

  if (loading) {
    return <Page title="Patient"><div className="panel"><div className="panel-body">Loading...</div></div></Page>;
  }

  if (!chart) {
    return (
      <Page title="Patient">
        <Notice tone="danger">{error || "Not found."}</Notice>
        <Link to="/patients" className="btn"><IconBack />Back to patients</Link>
      </Page>
    );
  }

  // The visit history as one chronological rail, newest first, with the
  // clinical records hung off the visit they belong to.
  const timeline: TimelineItem[] = chart.appointments
    .slice()
    .sort((a, b) => b.scheduled_for.localeCompare(a.scheduled_for))
    .map((a) => ({
      id: a.id,
      when: `${formatDateTime(a.scheduled_for)} · ${relative(a.scheduled_for)}`,
      tone: a.status === "completed" ? "ok"
        : a.status === "cancelled" || a.status === "no_show" ? "danger"
        : "accent",
      icon: a.status === "completed" ? <IconCheck />
        : a.status === "no_show" || a.status === "cancelled" ? <IconBan />
        : <IconCalendar />,
      title: (
        <div className="row row-wrap" style={{ gap: 8 }}>
          <span>{a.reason || "Consultation"}</span>
          <StatusPill status={a.status} />
          {a.status === "completed" && !a.has_diagnosis && (
            <button className="btn btn-sm" onClick={() => setWritingUp(a)}>
              <IconNotes />Write up
            </button>
          )}
          {(a.status === "scheduled" || a.status === "confirmed") && (
            <span className="btn-group">
              {a.status === "scheduled" && (
                <button className="btn btn-sm" disabled={busyId === a.id}
                        onClick={() => void move(a, "confirm")}>Confirm</button>
              )}
              <button className="btn btn-sm btn-primary" disabled={busyId === a.id}
                      onClick={() => void move(a, "complete")}>Complete</button>
              <button className="btn btn-sm btn-quiet" disabled={busyId === a.id}
                      onClick={() => void move(a, "no-show")}>No show</button>
            </span>
          )}
          <button className="btn btn-sm btn-quiet" onClick={() => setEditingNotes(a)}>
            Notes
          </button>
        </div>
      ),
      text: a.visit_notes || undefined,
    }));

  // Six months of visit counts. Short enough that every column is a month a
  // reader remembers, long enough to show a pattern.
  const months = (() => {
    const now = new Date();
    return Array.from({ length: 6 }, (_, i) => {
      const d = new Date(now.getFullYear(), now.getMonth() - (5 - i), 1);
      const n = chart.appointments.filter((a) => {
        const t = new Date(a.scheduled_for);
        return t.getFullYear() === d.getFullYear() && t.getMonth() === d.getMonth();
      }).length;
      return {
        label: d.toLocaleDateString(undefined, { month: "narrow" }),
        full: d.toLocaleDateString(undefined, { month: "long", year: "numeric" }),
        value: n,
      };
    });
  })();

  // Attended / still to come / did not happen. Cancelled and no-show are one
  // part on purpose: to the person reading a chart they are the same fact,
  // and splitting them would need a fourth colour this palette does not have.
  const outcome: Part[] = [
    { label: "Attended", value: chart.appointments.filter((a) => a.status === "completed").length, slot: "s3" },
    { label: "Still to come", value: chart.appointments.filter((a) => a.status === "scheduled" || a.status === "confirmed").length, slot: "s1" },
    { label: "Did not happen", value: chart.appointments.filter((a) => a.status === "cancelled" || a.status === "no_show").length, slot: "s2" },
  ];

  return (
    <Page
      title={chart.name}
      note={[
        chart.date_of_birth ? formatDate(chart.date_of_birth) : null,
        chart.blood_group || null,
        chart.emergency_contact ? `Emergency: ${chart.emergency_contact}` : null,
      ].filter(Boolean).join(" · ")}
      actions={<Link to="/patients" className="btn"><IconBack />Patients</Link>}
    >
      <Notice tone="danger">{error}</Notice>

      <div className="stat-row">
        <Stat tone="accent" icon={<IconCalendar />} label="Visits with you"
              value={chart.appointment_count} meta="on record" />
        <Stat icon={<IconStethoscope />} label="Diagnoses"
              value={chart.diagnoses.length} meta="you recorded" />
        <Stat icon={<IconPill />} label="Prescriptions"
              value={chart.prescriptions.length} meta="against those diagnoses" />
        <Stat icon={<IconCheck />} label="Next"
              value={chart.next_appointment ? relative(chart.next_appointment) : "—"}
              meta={chart.next_appointment ? formatDate(chart.next_appointment) : "nothing booked"} />
      </div>

      <div className="viz-row">
        <section className="panel">
          <div className="panel-body">
            <ColumnChart caption="Visits over the last six months"
                         unit="visits" data={months} />
          </div>
        </section>
        <section className="panel">
          <div className="panel-body">
            <SegmentBar caption="How these visits ended" parts={outcome} />
          </div>
        </section>
      </div>

      <div className="grid-2">
        <section className="panel">
          <div className="panel-head">
            <IconStethoscope />
            <h2>Diagnoses</h2>
          </div>
          {chart.diagnoses.length === 0 ? (
            <EmptyState title="Nothing recorded yet">
              <p>Complete a visit, then write it up from the rail on the right.</p>
            </EmptyState>
          ) : (
            <table>
              <thead>
                <tr><th>Condition</th><th>ICD-10</th><th>Recorded</th></tr>
              </thead>
              <tbody>
                {chart.diagnoses.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <div className="cell-strong">{d.disease_name}</div>
                      {d.notes && <div className="cell-sub">{d.notes}</div>}
                    </td>
                    <td><Pill mono>{d.icd10_code || "—"}</Pill></td>
                    <td className="cell-sub">{formatDate(d.recorded_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <IconPill />
            <h2>Prescriptions</h2>
          </div>
          {chart.prescriptions.length === 0 ? (
            <EmptyState title="Nothing prescribed" />
          ) : (
            <table>
              <thead>
                <tr><th>Medicine</th><th>Dosage</th><th className="num">Days</th></tr>
              </thead>
              <tbody>
                {chart.prescriptions.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="cell-strong">{p.medicine_name}</div>
                      <div className="cell-sub">{p.for_condition}</div>
                    </td>
                    <td>{p.dosage}</td>
                    <td className="num">{p.duration_days}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section className="panel" style={{ marginTop: 18 }}>
        <div className="panel-head">
          <IconCalendar />
          <h2>Visit history</h2>
          <span className="panel-head-note">with you only</span>
        </div>
        <div className="panel-body">
          {timeline.length === 0
            ? <EmptyState title="No visits" />
            : <Timeline items={timeline} />}
        </div>
        <div className="panel-foot">
          This is their history <strong>with you</strong>, not their history
          everywhere. That falls out of the scoped select rather than being
          enforced in this page.
        </div>
      </section>

      {writingUp && (
        <WriteUpDialog
          appointment={writingUp}
          onClose={() => setWritingUp(null)}
          onDone={() => { setWritingUp(null); load(); }}
        />
      )}

      {editingNotes && (
        <NotesDialog
          appointment={editingNotes}
          onClose={() => setEditingNotes(null)}
          onDone={() => { setEditingNotes(null); load(); }}
        />
      )}
    </Page>
  );
}

function NotesDialog(
  { appointment, onClose, onDone }:
  { appointment: Appointment; onClose: () => void; onDone: () => void },
) {
  const [text, setText] = useState(appointment.visit_notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setBusy(true); setError("");
    try {
      await api.put(`/api/appointments/${appointment.id}/notes/`, { visit_notes: text });
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Visit notes"
      icon={<IconNotes />}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="btn btn-primary" onClick={() => void save()} disabled={busy}>
            {busy ? "Saving..." : "Save"}
          </button>
        </>
      }
    >
      <Notice tone="danger">{error}</Notice>
      <div className="field">
        <label htmlFor="vn">{formatDateTime(appointment.scheduled_for)}</label>
        <textarea id="vn" rows={6} value={text}
                  onChange={(e) => setText(e.target.value)} />
        <div className="field-hint">Visible to the patient. Up to 4,000 characters.</div>
      </div>
    </Modal>
  );
}
