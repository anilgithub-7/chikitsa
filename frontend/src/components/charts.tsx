/**
 * Charts, built to one spec so they read as one system.
 *
 * Three forms, chosen by the job the data does rather than by what looks
 * busiest:
 *
 * - :func:`ColumnChart` -- magnitude over time. One series, so one hue and no
 *   legend; colour here means "how many", not "which".
 * - :func:`SegmentBar`  -- one whole split into at most three named parts.
 * - :func:`Sparkline`   -- shape only, inside a stat tile, no axes.
 *
 * Rules held across all three, because a chart that breaks them misleads:
 *
 * - **One baseline, one axis.** Never two y-scales; two measures of different
 *   size become two charts.
 * - **Colour never carries identity alone.** Every segment is named in the
 *   legend and, where it fits, on the segment itself. The three-part palette
 *   is a validated set -- red and green are deliberately absent as a pair,
 *   because to a deuteranope they measure 4.0 apart and are the same colour.
 * - **A table view exists.** Every chart renders its own numbers underneath on
 *   request, which is also the relief for the two light-mode fills that sit
 *   below 3:1 on white.
 * - **Marks are thin and quiet.** Bars cap at 24px with a 4px rounded top and
 *   a square foot on the baseline; gridlines are 1px, solid and recessive;
 *   touching segments are separated by a 2px gap in the surface colour rather
 *   than by a border.
 */

import { useId, useState } from "react";

/* The validated three-part categorical set. Light and dark are the same hues
   re-stepped for their own surface, not an automatic flip. Both orderings
   clear every gate at all-pairs, which is the stricter test. */
export const SERIES = ["s1", "s2", "s3"] as const;
export type SeriesSlot = (typeof SERIES)[number];

export interface Part {
  label: string;
  value: number;
  slot: SeriesSlot;
}

interface ColumnDatum {
  label: string;
  value: number;
  /** Shown in the tooltip instead of `label` when the axis tick is abbreviated. */
  full?: string;
}

function TableToggle({ open, onToggle, id }: {
  open: boolean; onToggle: () => void; id: string;
}) {
  return (
    <button
      className="viz-table-toggle"
      aria-expanded={open}
      aria-controls={id}
      onClick={onToggle}
    >
      {open ? "Hide numbers" : "Show numbers"}
    </button>
  );
}

/**
 * Columns for a count over time.
 *
 * Deliberately not a line: these are discrete buckets (a day, an hour), and a
 * line between them implies a value at 10:30 that the data does not have.
 */
export function ColumnChart({ data, caption, unit = "" }: {
  data: ColumnDatum[];
  caption: string;
  unit?: string;
}) {
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const tableId = useId();

  const peak = Math.max(1, ...data.map((d) => d.value));
  // Four gridlines at most, on whole numbers -- a tick at 2.5 appointments is
  // not a thing that can exist.
  const step = Math.max(1, Math.ceil(peak / 4));
  const top = Math.ceil(peak / step) * step;
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step).reverse();
  const empty = data.every((d) => d.value === 0);

  return (
    <figure className="viz">
      <figcaption className="viz-cap">
        <span>{caption}</span>
        <TableToggle open={table} onToggle={() => setTable((v) => !v)} id={tableId} />
      </figcaption>

      {empty ? (
        <p className="viz-empty">Nothing booked in this range.</p>
      ) : (
        <>
        {/* A readout rather than a floating tooltip. The panel this sits in
            clips its overflow, so a bubble over the first or last column
            would be cut in half; and a bubble over a full-height bar covers
            the very mark it describes. A fixed line costs one row of height
            and never collides. Its height is reserved either way, so the
            chart does not jump when the pointer arrives. */}
        <p className="viz-readout" role="status" aria-live="polite">
          {hover !== null
            ? <><b>{data[hover].value}</b>{unit ? ` ${unit}` : ""} &middot; {data[hover].full ?? data[hover].label}</>
            : <span className="muted">Hover a column for the exact count</span>}
        </p>
        <div className="viz-plot" onMouseLeave={() => setHover(null)}>
          <div className="viz-ticks" aria-hidden="true">
            {ticks.map((t) => <span key={t}>{t}</span>)}
          </div>
          <div className="viz-grid" aria-hidden="true">
            {ticks.map((t) => <div key={t} className="viz-line" />)}
          </div>
          <div className="viz-bars" role="img"
               aria-label={`${caption}. ${data.map((d) => `${d.full ?? d.label}: ${d.value}`).join(", ")}`}>
            {data.map((d, i) => (
              <div
                key={d.label}
                className="viz-slot"
                onMouseEnter={() => setHover(i)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
                tabIndex={0}
                aria-label={`${d.full ?? d.label}: ${d.value}${unit ? ` ${unit}` : ""}`}
              >
                <div
                  className="viz-bar"
                  data-on={d.value > 0}
                  data-hot={hover === i}
                  style={{ height: `${(d.value / top) * 100}%` }}
                />
                <span className="viz-xtick">{d.label}</span>
              </div>
            ))}
          </div>
        </div>
        </>
      )}

      {table && (
        <table className="viz-table" id={tableId}>
          <tbody>
            {data.map((d) => (
              <tr key={d.label}>
                <th scope="row">{d.full ?? d.label}</th>
                <td>{d.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </figure>
  );
}

/**
 * One whole, split into named parts.
 *
 * Capped at three parts on purpose. A fourth would put two hues on screen
 * that a colourblind reader cannot separate at all-pairs, and the honest fix
 * is to fold the tail into "Other" rather than to invent a fourth colour.
 *
 * A share is printed on any segment wide enough to hold it, and every part is
 * named in the legend regardless -- so identity never rests on hue.
 */
export function SegmentBar({ parts, caption, total }: {
  parts: Part[];
  caption: string;
  total?: number;
}) {
  const [table, setTable] = useState(false);
  const tableId = useId();
  const sum = total ?? parts.reduce((n, p) => n + p.value, 0);
  const shown = parts.filter((p) => p.value > 0);

  if (!sum) {
    return (
      <figure className="viz">
        <figcaption className="viz-cap"><span>{caption}</span></figcaption>
        <p className="viz-empty">No visits recorded yet.</p>
      </figure>
    );
  }

  // One part is not a split. A bar filled end to end states only that the
  // single category is the whole of it, which a sentence says faster and
  // without looking like a chart that failed to load.
  if (shown.length === 1) {
    return (
      <figure className="viz">
        <figcaption className="viz-cap"><span>{caption}</span></figcaption>
        <p className="viz-only">
          <i className="viz-dot" data-slot={shown[0].slot} aria-hidden="true" />
          {/* One span, not loose text nodes: the parent is a flex row, and
              each bare node would become its own item with a gap before it --
              which put a space in front of the full stop. */}
          <span>
            All {sum} {sum === 1 ? "visit" : "visits"}: <b>{shown[0].label.toLowerCase()}</b>.
          </span>
        </p>
      </figure>
    );
  }

  return (
    <figure className="viz">
      <figcaption className="viz-cap">
        <span>{caption}</span>
        <TableToggle open={table} onToggle={() => setTable((v) => !v)} id={tableId} />
      </figcaption>

      <div className="viz-seg" role="img"
           aria-label={`${caption}. ${shown.map((p) => `${p.label}: ${p.value} of ${sum}`).join(", ")}`}>
        {shown.map((p) => {
          const pct = (p.value / sum) * 100;
          return (
            <div
              key={p.label}
              className="viz-seg-part"
              data-slot={p.slot}
              style={{ flexBasis: `${pct}%` }}
              title={`${p.label}: ${p.value}`}
            />
          );
        })}
      </div>

      <ul className="viz-legend">
        {shown.map((p) => (
          <li key={p.label}>
            <i className="viz-dot" data-slot={p.slot} aria-hidden="true" />
            {p.label}
            <b>{p.value}</b>
          </li>
        ))}
      </ul>

      {table && (
        <table className="viz-table" id={tableId}>
          <tbody>
            {shown.map((p) => (
              <tr key={p.label}>
                <th scope="row">{p.label}</th>
                <td>{p.value}</td>
                <td className="muted">{Math.round((p.value / sum) * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </figure>
  );
}

/**
 * Shape without axes, for inside a stat tile.
 *
 * No tooltip and no numbers: a sparkline's whole job is the silhouette, and
 * the figure it sits beside already carries the value. The end dot takes a
 * 2px ring in the surface colour so it stays legible where it overlaps the
 * line.
 */
export function Sparkline({ points, label }: { points: number[]; label: string }) {
  if (points.length < 2) return null;
  const w = 120, h = 32, pad = 3;
  const peak = Math.max(1, ...points);
  const xs = (i: number) => pad + (i * (w - pad * 2)) / (points.length - 1);
  const ys = (v: number) => h - pad - (v / peak) * (h - pad * 2);
  const line = points.map((v, i) => `${xs(i)},${ys(v)}`).join(" ");
  const area = `${pad},${h - pad} ${line} ${w - pad},${h - pad}`;
  const lastX = xs(points.length - 1), lastY = ys(points[points.length - 1]);

  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label}
         preserveAspectRatio="none">
      <polygon className="spark-area" points={area} />
      <polyline className="spark-line" points={line} />
      <circle className="spark-dot" cx={lastX} cy={lastY} r="3.5" />
    </svg>
  );
}

/**
 * Ranked horizontal bars, one hue, largest first.
 *
 * The form to reach for when the categories have long names and the reader's
 * job is to compare them: bars on one baseline compare far more exactly than
 * segments laid end to end, and a horizontal axis has room for "Amoxicillin"
 * where a column chart does not.
 *
 * One hue, because the bars are a magnitude and not an identity -- giving each
 * medicine its own colour would imply a grouping that is not there.
 */
export function BarList({ rows, caption, unit }: {
  rows: Array<{ label: string; value: number; note?: string }>;
  caption: string;
  unit: string;
}) {
  const [table, setTable] = useState(false);
  const tableId = useId();
  const ranked = [...rows].sort((a, b) => b.value - a.value);
  const peak = Math.max(1, ...ranked.map((r) => r.value));

  if (!ranked.length) {
    return (
      <figure className="viz">
        <figcaption className="viz-cap"><span>{caption}</span></figcaption>
        <p className="viz-empty">Nothing on record.</p>
      </figure>
    );
  }

  return (
    <figure className="viz">
      <figcaption className="viz-cap">
        <span>{caption}</span>
        <TableToggle open={table} onToggle={() => setTable((v) => !v)} id={tableId} />
      </figcaption>

      <div className="viz-rows">
        {ranked.map((r) => (
          <div className="viz-rank" key={r.label}>
            <div className="viz-rank-head">
              <span className="viz-rank-name" title={r.note ?? r.label}>{r.label}</span>
              <b>{r.value}<span className="viz-rank-unit"> {unit}</span></b>
            </div>
            <div className="viz-track">
              <div className="viz-fill" style={{ width: `${(r.value / peak) * 100}%` }} />
            </div>
          </div>
        ))}
      </div>

      {table && (
        <table className="viz-table" id={tableId}>
          <tbody>
            {ranked.map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.note ?? r.label}</th>
                <td>{r.value} {unit}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </figure>
  );
}

/**
 * One ratio against its whole.
 *
 * Two parts is not a part-to-whole chart -- a two-slice split is the shape a
 * pie chart gets rightly criticised for, because the reader has to compare
 * two lengths laid end to end when a single filled track states the same
 * thing directly. The track is a light step of the fill's own hue, so the
 * ratio reads as one measure rather than as two competing categories.
 */
export function Meter({ value, total, caption, noun, hint }: {
  value: number;
  total: number;
  caption: string;
  /** Plural noun for the figures, e.g. "visits". */
  noun: string;
  hint?: string;
}) {
  const pct = total > 0 ? Math.round((value / total) * 100) : 0;
  return (
    <figure className="viz">
      <figcaption className="viz-cap"><span>{caption}</span></figcaption>
      {total === 0 ? (
        <p className="viz-empty">Nothing on record yet.</p>
      ) : (
        <>
          <p className="meter-figure">
            {value}<span className="meter-of"> of {total} {noun}</span>
          </p>
          <div className="viz-track" role="img"
               aria-label={`${value} of ${total} ${noun}, ${pct} percent`}>
            <div className="viz-fill" style={{ width: `${pct}%` }} />
          </div>
          {hint && <p className="meter-hint">{hint}</p>}
        </>
      )}
    </figure>
  );
}
