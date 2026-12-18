import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Paged, type Patient } from "../lib/api";
import { formatDate, relative } from "../lib/format";
import {
  Avatar,DataTable, EmptyState, Notice, Page, Pill, type Column,
} from "../components/ui";
import { IconPatients, IconShield } from "../components/icons";

export default function Patients() {
  const nav = useNavigate();
  const [rows, setRows] = useState<Patient[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api.get<Paged<Patient>>("/api/patients/?limit=100")
      .then((p) => { setRows(p.results); setError(""); })
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : "Could not load patients."))
      .finally(() => setLoading(false));
  }, []);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? rows.filter((p) => p.name.toLowerCase().includes(q)) : rows;
  }, [rows, query]);

  const columns: Column<Patient>[] = [
    {
      key: "name",
      header: "Patient",
      cell: (p) => (
        <div className="cell-person">
          <Avatar name={p.name} />
          <div style={{ minWidth: 0 }}>
            <div className="cell-strong">{p.name}</div>
            <div className="cell-sub">
              {p.date_of_birth ? formatDate(p.date_of_birth) : "No date of birth"}
              {p.blood_group ? ` · ${p.blood_group}` : ""}
            </div>
          </div>
        </div>
      ),
    },
    {
      key: "visits",
      header: "Visits",
      align: "num",
      cell: (p) => p.appointment_count,
    },
    {
      key: "last",
      header: "Last seen",
      cell: (p) => (p.last_seen
        ? <>
            <div>{formatDate(p.last_seen)}</div>
            <div className="cell-sub">{relative(p.last_seen)}</div>
          </>
        : <span className="muted">Never</span>),
    },
    {
      key: "next",
      header: "Next",
      cell: (p) => (p.next_appointment
        ? <Pill tone="accent">{relative(p.next_appointment)}</Pill>
        : <span className="muted">—</span>),
    },
  ];

  return (
    <Page title="Patients" note="Everyone you have seen, or are due to see">
      <Notice tone="danger">{error}</Notice>

      <div className="field" style={{ maxWidth: 320 }}>
        <label htmlFor="q">Search</label>
        <input id="q" value={query} placeholder="Name"
               onChange={(e) => setQuery(e.target.value)} />
      </div>

      <section className="panel">
        <div className="panel-head">
          <IconPatients />
          <h2>Patient list</h2>
          <span className="panel-head-note">
            {loading ? "loading" : `${shown.length} of ${rows.length}`}
          </span>
        </div>
        <DataTable
          columns={columns}
          rows={shown}
          loading={loading}
          rowKey={(p) => p.id}
          onRowClick={(p) => nav(`/patients/${p.id}`)}
          empty={
            <EmptyState title={query ? "Nobody matches that" : "No patients yet"}>
              <p>
                {query
                  ? "Clear the search to see the full list."
                  : "A patient appears here once they have an appointment with you."}
              </p>
            </EmptyState>
          }
        />
      </section>

      <div className="footnote">
        <IconShield />
        <span>
          There is no browse-everyone path. A patient is reachable only through
          an appointment with you, which is a <code>WHERE</code> clause in the
          scoped select rather than a check after the rows come back.
        </span>
      </div>
    </Page>
  );
}
