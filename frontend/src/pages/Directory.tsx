import { useEffect, useMemo, useState } from "react";
import { api, ApiError, type Doctor, type Paged } from "../lib/api";
import { EmptyState, Notice, Page, Pill } from "../components/ui";
import { IconCalendar, IconDirectory } from "../components/icons";
import { formatDateTime } from "../lib/format";
import { useAuth } from "../lib/auth";

export default function Directory() {
  const { user } = useAuth();
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [specialty, setSpecialty] = useState("");
  const [city, setCity] = useState("");
  const [booking, setBooking] = useState<Doctor | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const params = new URLSearchParams();
    if (specialty) params.set("specialty", specialty);
    if (city) params.set("city", city);
    api.get<Paged<Doctor>>(`/api/doctors/?${params}`)
      .then((d) => setDoctors(d.results))
      .catch((e) => setError(e.message));
  }, [specialty, city]);

  const specialties = useMemo(
    () => [...new Set(doctors.map((d) => d.specialty))].sort(),
    [doctors],
  );

  return (
    <Page title="Find a doctor" note="Directory for every hospital in the clinic group">
      <Notice tone="danger">{error}</Notice>

      <div style={{ display: "flex", gap: 10, marginBottom: 16, flexWrap: "wrap" }}>
        <div className="field" style={{ marginBottom: 0, minWidth: 190 }}>
          <label htmlFor="specialty">Specialty</label>
          <select id="specialty" value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
            <option value="">Any specialty</option>
            {specialties.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
        <div className="field" style={{ marginBottom: 0, minWidth: 190 }}>
          <label htmlFor="city">City</label>
          <input id="city" value={city} placeholder="Kathmandu, Lalitpur, Pokhara"
                 onChange={(e) => setCity(e.target.value)} />
        </div>
      </div>

      <section className="panel">
        {doctors.length === 0 ? (
          <EmptyState icon={<IconDirectory />} title="No doctors match that">
            <p>Clear a filter and try again.</p>
          </EmptyState>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Doctor</th><th>Specialty</th><th>Hospital</th>
                <th className="num">Fee</th><th />
              </tr>
            </thead>
            <tbody>
              {doctors.map((d) => (
                <tr key={d.id}>
                  <td className="cell-strong">{d.name}</td>
                  <td>{d.specialty}</td>
                  <td>
                    <div>{d.hospital_name}</div>
                    <div className="cell-sub">{d.city}</div>
                  </td>
                  <td className="num">Rs {Number(d.consultation_fee).toLocaleString("en-IN")}</td>
                  <td style={{ textAlign: "right" }}>
                    {user?.role === "patient" && (
                      <button className="btn btn-sm" onClick={() => { setBooking(d); setError(""); }}>
                        <IconCalendar />Book
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {booking && (
        <BookingPanel doctor={booking} onClose={() => setBooking(null)} />
      )}
    </Page>
  );
}

function BookingPanel({ doctor, onClose }: { doctor: Doctor; onClose: () => void }) {
  const [when, setWhen] = useState("");
  const [reason, setReason] = useState("");
  const [taken, setTaken] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<{ taken: { taken_slot: string }[] }>(`/api/doctors/${doctor.id}/availability/`)
      .then((r) => setTaken(r.taken.map((t) => t.taken_slot)))
      .catch(() => undefined);
  }, [doctor.id]);

  async function book() {
    setBusy(true); setError(""); setMessage("");
    try {
      await api.post("/api/appointments/", {
        doctor: doctor.id, scheduled_for: when, reason,
      });
      setMessage(`Booked with ${doctor.name}.`);
      setWhen(""); setReason("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not book that.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head">
        <h2>Book with {doctor.name}</h2>
        <button className="btn btn-quiet" onClick={onClose}>Close</button>
      </div>
      <div className="panel-body">
        <Notice tone="ok">{message}</Notice>
        <Notice tone="danger">{error}</Notice>

        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="when">Date and time</label>
            <input id="when" type="datetime-local" value={when}
                   onChange={(e) => setWhen(e.target.value)} />
          </div>
          <div className="field" style={{ marginBottom: 0, flex: 1, minWidth: 200 }}>
            <label htmlFor="reason">Reason</label>
            <input id="reason" value={reason} placeholder="Three-month review"
                   onChange={(e) => setReason(e.target.value)} />
          </div>
          <button className="btn btn-primary" disabled={busy || !when} onClick={() => void book()}>
            {busy ? "Booking..." : "Confirm"}
          </button>
        </div>

        {taken.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <div className="stat-label" style={{ marginBottom: 6 }}>Already booked</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {taken.map((t) => <Pill key={t}>{formatDateTime(t)}</Pill>)}
            </div>
            <p className="field-hint" style={{ marginTop: 8 }}>
              Times only. The directory never shows who holds a slot.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
