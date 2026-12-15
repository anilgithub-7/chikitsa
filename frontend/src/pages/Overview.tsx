import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Appointment, type Paged, type Summary } from "../lib/api";
import { formatDateTime, relative } from "../lib/format";
import { Empty, Page, StatusTag } from "../components/Page";
import { useAuth } from "../lib/auth";

export default function Overview() {
  const { user } = useAuth();
  const [summary, setSummary] = useState<Summary | null>(null);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      api.get<Summary>("/api/summary/"),
      api.get<Paged<Appointment>>("/api/appointments/?upcoming=1&status=scheduled"),
    ])
      .then(([s, a]) => { setSummary(s); setAppointments(a.results); })
      .catch((e) => setError(e.message));
  }, []);

  const isClinician = user?.role !== "patient";

  return (
    <Page
      title="Overview"
      note={isClinician ? "Appointments booked with you" : "Your clinic record at a glance"}
    >
      {error && <div className="notice notice-stop">{error}</div>}

      <div className="stat-row">
        <div className="stat">
          <div className="stat-label">Upcoming</div>
          <div className="stat-value">{summary?.upcoming_appointments ?? "--"}</div>
          <div className="stat-meta">scheduled appointments</div>
        </div>
        <div className="stat">
          <div className="stat-label">All visits</div>
          <div className="stat-value">{summary?.total_appointments ?? "--"}</div>
          <div className="stat-meta">on record</div>
        </div>
        <div className="stat">
          <div className="stat-label">Diagnoses</div>
          <div className="stat-value">{summary?.diagnoses ?? "--"}</div>
          <div className="stat-meta">recorded by a clinician</div>
        </div>
        <div className="stat">
          <div className="stat-label">Prescriptions</div>
          <div className="stat-value">{summary?.prescriptions ?? "--"}</div>
          <div className="stat-meta">with dosage</div>
        </div>
        {isClinician && (
          <div className="stat">
            <div className="stat-label">Patients</div>
            <div className="stat-value">{summary?.patients_in_reach ?? "--"}</div>
            <div className="stat-meta">reachable through an appointment</div>
          </div>
        )}
      </div>

      <section className="panel">
        <div className="panel-head">
          <h2>Next appointments</h2>
          <Link to="/directory" className="btn">Book another</Link>
        </div>
        {appointments.length === 0 ? (
          <Empty title="Nothing scheduled">
            <p style={{ fontSize: 13 }}>
              Find a doctor in the <Link to="/directory">directory</Link>, or just
              ask the <Link to="/assistant">assistant</Link>.
            </p>
          </Empty>
        ) : (
          <table>
            <thead>
              <tr>
                <th>When</th><th>Doctor</th><th>Where</th><th>Reason</th><th>Status</th>
              </tr>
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
                    <div className="cell-sub">{a.specialty}</div>
                  </td>
                  <td>{a.hospital_name}</td>
                  <td className="cell-sub">{a.reason || "--"}</td>
                  <td><StatusTag status={a.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </Page>
  );
}
