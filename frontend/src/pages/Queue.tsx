import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api, ApiError, type Appointment, type Paged, type Summary,
} from "../lib/api";
import { formatDateTime, relative } from "../lib/format";
import {
  Avatar, DataTable, EmptyState, Notice, Page, Pill, Stat, StatusPill,
  type Column,
} from "../components/ui";
import {
  IconBan, IconCheck, IconClock, IconInbox, IconNotes, IconPatients,
  IconStethoscope,
} from "../components/icons";
import { useToast } from "../components/feedback";
import { ColumnChart, SegmentBar, type Part } from "../components/charts";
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
        <div className="cell-person">
          <Avatar name={a.patient_name} />
          <div style={{ minWidth: 0 }}>
            <div className="cell-strong">{a.patient_name}</div>
            <div className="cell-sub">{a.reason || "No reason given"}</div>
          </div>
        </div>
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

  // Buckets for the load chart. Hours when the range is one day, days
  // otherwise -- an hour column across a fortnight would be 336 slots of
  // mostly nothing, which is a texture, not a chart.
  const buckets = (() => {
    if (days === 1) {
      // Clinic hours only. A 24-hour axis to show six appointments wastes
      // three quarters of the width on rows of zero.
      return Array.from({ length: 12 }, (_, i) => {
        const hour = 8 + i;
        const n = rows.filter((r) => new Date(r.scheduled_for).getHours() === hour).length;
        const am = hour < 12;
        const h12 = hour % 12 === 0 ? 12 : hour % 12;
        return {
          label: i % 2 === 0 ? `${h12}` : "",
          full: `${h12}:00 ${am ? "am" : "pm"}`,
          value: n,
        };
      });
    }
    const start = new Date(); start.setHours(0, 0, 0, 0);
    return Array.from({ length: days }, (_, i) => {
      const d = new Date(start); d.setDate(d.getDate() + i);
      const n = rows.filter((r) => {
        const t = new Date(r.scheduled_for);
        return t.getFullYear() === d.getFullYear()
          && t.getMonth() === d.getMonth()
          && t.getDate() === d.getDate();
      }).length;
      return {
        label: days > 7 && i % 2 === 1 ? "" : d.toLocaleDateString(undefined, { weekday: "narrow" }),
        full: d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" }),
        value: n,
      };
    });
  })();

  // Where the range stands. Three parts, which is the cap: a fourth would
  // need a colour a colourblind reader cannot separate from one already here.
  const mix: Part[] = [
    { label: "Written up", value: rows.filter((r) => r.has_diagnosis).length, slot: "s3" },
    { label: "Confirmed", value: rows.filter((r) => r.status === "confirmed" && !r.has_diagnosis).length, slot: "s1" },
    { label: "Not yet confirmed", value: waiting, slot: "s2" },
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

      <div className="viz-row">
        <section className="panel">
          <div className="panel-body">
            <ColumnChart
              caption={days === 1 ? "When they arrive" : "Load across the range"}
              unit="appointments"
              data={buckets}
            />
          </div>
        </section>
        <section className="panel">
          <div className="panel-body">
            <SegmentBar caption="Where this range stands" parts={mix} />
          </div>
        </section>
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
