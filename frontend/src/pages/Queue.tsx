import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api, ApiError, type Appointment, type Paged, type Summary,
} from "../lib/api";
import { formatDateTime, relative } from "../lib/format";
import {
  DataTable, EmptyState, Notice, Page, Pill, Stat, StatusPill, type Column,
} from "../components/ui";
import {
  IconBan, IconCheck, IconClock, IconInbox, IconNotes, IconPatients,
  IconStethoscope,
} from "../components/icons";
import { useToast } from "../components/feedback";
import { WriteUpDialog } from "./WriteUp";

/**
 * The doctor's landing page: a working queue, not a dashboard.
 *
 * Every action here is a state transition the backend owns. The buttons are
 * rendered from `_TRANSITIONS` as the API reports it through the current
 * status, so the UI cannot offer a move the server will refuse — and if it
 * ever does, the server still refuses it.
 */
const LABEL: Record<string, string> = {
  confirm: "Appointment confirmed",
  complete: "Visit completed",
  "no-show": "Marked as a no-show",
};

export default function Queue() {
  const [rows, setRows] = useState<Appointment[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [days, setDays] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [writingUp, setWritingUp] = useState<Appointment | null>(null);
  const toast = useToast();

  const load = useCallback(() => {
    setLoading(true);
    Promise.all([
      api.get<Paged<Appointment>>(`/api/queue/?days=${days}`),
      api.get<Summary>("/api/summary/"),
    ])
      .then(([q, s]) => { setRows(q.results); setSummary(s); setError(""); })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load the queue."))
      .finally(() => setLoading(false));
  }, [days]);

  useEffect(load, [load]);

  async function move(a: Appointment, action: "confirm" | "complete" | "no-show") {
    setBusyId(a.id);
    setError("");
    try {
      await api.post(`/api/appointments/${a.id}/${action}/`);
      toast.ok(LABEL[action], a.patient_name);
      load();
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "That move was refused.";
      setError(message);
      toast.danger("Refused", message);
    } finally {
      setBusyId(null);
    }
  }

  const waiting = rows.filter((a) => a.status === "scheduled").length;
  const unwritten = rows.filter((a) => a.status === "completed" && !a.has_diagnosis).length;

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
      key: "patient",
      header: "Patient",
      cell: (a) => (
        <>
          <div className="cell-strong">{a.patient_name}</div>
          <div className="cell-sub">{a.reason || "No reason given"}</div>
        </>
      ),
    },
    {
      key: "where",
      header: "Where",
      cell: (a) => <span className="cell-sub">{a.hospital_name}</span>,
    },
    {
      key: "status",
      header: "Status",
      cell: (a) => (
        <div className="row" style={{ gap: 6 }}>
          <StatusPill status={a.status} />
          {a.status === "completed" && (
            a.has_diagnosis
              ? <Pill tone="ok">Written up</Pill>
              : <Pill tone="warn">Needs a write-up</Pill>
          )}
        </div>
      ),
    },
    {
      key: "do",
      header: "",
      align: "right",
      cell: (a) => {
        const busy = busyId === a.id;
        return (
          <div className="cell-actions">
            {a.status === "scheduled" && (
              <button className="btn btn-sm" disabled={busy}
                      onClick={() => void move(a, "confirm")}>
                <IconCheck />Confirm
              </button>
            )}
            {(a.status === "scheduled" || a.status === "confirmed") && (
              <>
                <button className="btn btn-sm btn-primary" disabled={busy}
                        onClick={() => void move(a, "complete")}>
                  Complete
                </button>
                <button className="btn btn-sm btn-quiet" disabled={busy}
                        title="Mark as a no-show"
                        onClick={() => void move(a, "no-show")}>
                  <IconBan />
                </button>
              </>
            )}
            {a.status === "completed" && !a.has_diagnosis && (
              <button className="btn btn-sm" onClick={() => setWritingUp(a)}>
                <IconNotes />Write up
              </button>
            )}
          </div>
        );
      },
    },
  ];

  return (
    <Page
      title="Today"
      note="Appointments booked with you, soonest first"
      actions={
        <div className="segmented" role="group" aria-label="Range">
          {[[1, "Today"], [7, "7 days"], [14, "14 days"]].map(([value, label]) => (
            <button
              key={value}
              aria-pressed={days === value}
              onClick={() => setDays(value as number)}
            >
              {label}
            </button>
          ))}
        </div>
      }
    >
      <Notice tone="danger">{error}</Notice>

      <div className="stat-row">
        <Stat
          tone="accent"
          icon={<IconClock />}
          label="In this range"
          value={loading ? "--" : rows.length}
          meta={days === 1 ? "live appointments today" : `over ${days} days`}
        />
        <Stat
          icon={<IconCheck />}
          label="Unconfirmed"
          value={loading ? "--" : waiting}
          meta="still only scheduled"
        />
        <Stat
          tone={unwritten > 0 ? "warn" : undefined}
          icon={<IconNotes />}
          label="Awaiting write-up"
          value={loading ? "--" : unwritten}
          meta="completed, no diagnosis"
        />
        <Stat
          icon={<IconPatients />}
          label="Patients"
          value={summary?.patients_in_reach ?? "--"}
          meta="reachable through an appointment"
        />
      </div>

      <section className="panel">
        <div className="panel-head">
          <IconStethoscope />
          <h2>Queue</h2>
          <span className="panel-head-note">
            {loading ? "loading" : `${rows.length} shown`}
          </span>
        </div>
        <DataTable
          columns={columns}
          rows={rows}
          loading={loading}
          rowKey={(a) => a.id}
          empty={
            <EmptyState
              icon={<IconInbox />}
              title={days === 1 ? "Nothing booked today" : "Nothing in this range"}
            >
              <p>
                Patients book through the directory. Widen the range above, or
                look at the whole list in <Link to="/patients">Patients</Link>.
              </p>
            </EmptyState>
          }
        />
      </section>

      <div className="footnote">
        <IconStethoscope />
        <span>
          A visit takes exactly one diagnosis. Completing a visit does not
          release its slot — the uniqueness rule covers scheduled and confirmed
          appointments only, so the hour stays spoken for in the record.
        </span>
      </div>

      {writingUp && (
        <WriteUpDialog
          appointment={writingUp}
          onClose={() => setWritingUp(null)}
          onDone={() => { setWritingUp(null); load(); }}
        />
      )}
    </Page>
  );
}
