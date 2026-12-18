import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api, type Appointment, type Diagnosis, type Paged, type Prescription,
  type Summary,
} from "../lib/api";
import { formatDate, formatDateTime, relative } from "../lib/format";
import { BarList, Meter } from "../components/charts";
import {
  DataTable, EmptyState, Notice, Page, Pill, Stat, StatusPill, type Column,
} from "../components/ui";
import {
  IconCalendar, IconChat, IconDirectory, IconPill, IconShield,
  IconStethoscope,
} from "../components/icons";

/**
 * The patient's landing page. A doctor never reaches this route — the router
 * sends them to the queue — so this page can speak in the second person
 * throughout instead of hedging between two audiences.
 */
export default function Overview() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [prescriptions, setPrescriptions] = useState<Prescription[]>([]);
  const [diagnoses, setDiagnoses] = useState<Diagnosis[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      api.get<Summary>("/api/summary/"),
      api.get<Paged<Appointment>>("/api/appointments/?upcoming=1"),
      api.get<Paged<Prescription>>("/api/prescriptions/"),
      api.get<Paged<Diagnosis>>("/api/diagnoses/"),
    ])
      .then(([s, a, p, d]) => {
        setSummary(s);
        setAppointments(a.results);
        setPrescriptions(p.results);
        setDiagnoses(d.results);
      })
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : "Could not load your records."))
      .finally(() => setLoading(false));
  }, []);

  const next = appointments[0];

  const columns: Column<Appointment>[] = [
    {
      key: "when",
      header: "When",
      cell: (a) => (
        <>
          <div className="cell-strong">{formatDateTime(a.scheduled_for)}</div>
          <div className="cell-sub">{relative(a.scheduled_for)}</div>
        </>
      ),
    },
    {
      key: "doctor",
      header: "Doctor",
      cell: (a) => (
        <>
          <div className="cell-strong">{a.doctor_name}</div>
          <div className="cell-sub">{a.specialty}</div>
        </>
      ),
    },
    { key: "where", header: "Where", cell: (a) => a.hospital_name },
    {
      key: "reason",
      header: "Reason",
      cell: (a) => <span className="cell-sub">{a.reason || "—"}</span>,
    },
    { key: "status", header: "Status", cell: (a) => <StatusPill status={a.status} /> },
  ];

  // Visits attended, against the total. A subtraction rather than its own
  // count, so it can never disagree with the figure the stat row shows.
  const upcoming = summary?.upcoming_appointments ?? 0;
  const total = summary?.total_appointments ?? 0;

  return (
    <Page
      title="Overview"
      note="Your clinic record at a glance"
      actions={
        <>
          <Link to="/assistant" className="btn"><IconChat />Ask</Link>
          <Link to="/directory" className="btn btn-primary"><IconCalendar />Book</Link>
        </>
      }
    >
      <Notice tone="danger">{error}</Notice>

      {next && (
        <section className="panel panel-accent" style={{ marginBottom: 20 }}>
          <div className="panel-body row row-wrap" style={{ gap: 16 }}>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="stat-label">Next appointment</div>
              <div style={{ fontSize: 19, fontWeight: 580, marginTop: 4, letterSpacing: "-0.02em" }}>
                {next.doctor_name} · {formatDateTime(next.scheduled_for)}
              </div>
              <div className="muted small" style={{ marginTop: 2 }}>
                {next.specialty} at {next.hospital_name} · {relative(next.scheduled_for)}
                {next.reason ? ` · ${next.reason}` : ""}
              </div>
            </div>
            <StatusPill status={next.status} />
          </div>
        </section>
      )}

      <div className="stat-row">
        <Stat tone="accent" icon={<IconCalendar />} label="Upcoming"
              value={loading ? "--" : summary?.upcoming_appointments ?? 0}
              meta="scheduled or confirmed" />
        <Stat icon={<IconCalendar />} label="All visits"
              value={loading ? "--" : summary?.total_appointments ?? 0}
              meta="on record" />
        <Stat icon={<IconStethoscope />} label="Diagnoses"
              value={loading ? "--" : summary?.diagnoses ?? 0}
              meta="recorded by a clinician" />
        <Stat icon={<IconPill />} label="Prescriptions"
              value={loading ? "--" : summary?.prescriptions ?? 0}
              meta="with dosage" />
      </div>

      <div className="viz-row">
        <section className="panel">
          <div className="panel-body">
            <BarList
              caption="How long each course runs"
              unit="days"
              rows={prescriptions.map((x) => ({
                label: x.medicine_name,
                value: x.duration_days,
                note: `${x.medicine_name} — ${x.dosage}`,
              }))}
            />
          </div>
        </section>
        <section className="panel">
          <div className="panel-body">
            <Meter
              caption="Your visits so far"
              value={Math.max(0, total - upcoming)}
              total={total}
              noun="visits"
              hint={upcoming > 0
                ? `${upcoming} still to come.`
                : "Nothing booked at the moment."}
            />
          </div>
        </section>
      </div>

      <section className="panel" style={{ marginBottom: 18 }}>
        <div className="panel-head">
          <IconCalendar />
          <h2>Coming up</h2>
          <Link to="/records" className="btn btn-sm btn-quiet">All visits</Link>
        </div>
        <DataTable
          columns={columns}
          rows={appointments}
          loading={loading}
          rowKey={(a) => a.id}
          empty={
            <EmptyState icon={<IconCalendar />} title="Nothing scheduled"
              action={
                <Link to="/directory" className="btn btn-primary">
                  <IconDirectory />Find a doctor
                </Link>
              }
            >
              <p>Book from the directory, or just ask the assistant to do it.</p>
            </EmptyState>
          }
        />
      </section>

      <div className="grid-2">
        <section className="panel">
          <div className="panel-head">
            <IconPill />
            <h2>Current prescriptions</h2>
          </div>
          {prescriptions.length === 0 ? (
            <EmptyState icon={<IconPill />} title="Nothing prescribed" />
          ) : (
            <table>
              <tbody>
                {prescriptions.slice(0, 5).map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="cell-strong">{p.medicine_name}</div>
                      <div className="cell-sub">{p.dosage}</div>
                    </td>
                    <td className="cell-sub">{p.for_condition}</td>
                    <td className="num">{p.duration_days} d</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <IconStethoscope />
            <h2>Recent diagnoses</h2>
          </div>
          {diagnoses.length === 0 ? (
            <EmptyState icon={<IconStethoscope />} title="Nothing recorded" />
          ) : (
            <table>
              <tbody>
                {diagnoses.slice(0, 5).map((d) => (
                  <tr key={d.id}>
                    <td>
                      <div className="cell-strong">{d.disease_name}</div>
                      <div className="cell-sub">{d.doctor_name}</div>
                    </td>
                    <td><Pill mono>{d.icd10_code || "—"}</Pill></td>
                    <td className="cell-sub">{formatDate(d.recorded_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <div className="footnote">
        <IconShield />
        <span>
          Everything here was entered by a clinician. The assistant can read it
          and book or cancel an appointment for you — it cannot diagnose you or
          change a prescription.
        </span>
      </div>
    </Page>
  );
}
