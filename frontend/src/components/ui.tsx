/**
 * Shared primitives.
 *
 * These exist because five pages were each hand-rolling a loading state, an
 * empty state and a status colour, and they had drifted apart. A table that
 * is empty for one reason should not look different from a table that is
 * empty for another.
 */
import { useEffect, useRef, type ReactNode } from "react";
import {
  IconAlert, IconCheck, IconClose, IconInbox, IconInfo, IconShield,
} from "./icons";
import { Figure } from "./feedback";

/* --- page frame ----------------------------------------------------------- */

export function Page(
  { title, note, actions, children }:
  { title: string; note?: string; actions?: ReactNode; children: ReactNode },
) {
  return (
    <>
      <header className="topbar">
        <div className="topbar-text">
          <h1>{title}</h1>
          {note && <div className="page-note">{note}</div>}
        </div>
        {actions && <div className="topbar-actions">{actions}</div>}
      </header>
      <div className="content">{children}</div>
    </>
  );
}

/* --- status --------------------------------------------------------------- */

const STATUS_LABEL: Record<string, string> = {
  scheduled: "Scheduled",
  confirmed: "Confirmed",
  completed: "Completed",
  cancelled: "Cancelled",
  no_show: "No show",
};

export function StatusPill({ status }: { status: string }) {
  return (
    <span className={`pill is-${status}`}>
      <span className="pill-dot" />
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

export function Pill(
  { tone = "neutral", mono, children }:
  { tone?: "neutral" | "ok" | "warn" | "danger" | "accent"; mono?: boolean; children: ReactNode },
) {
  const cls = tone === "neutral" ? "pill" : `pill pill-${tone}`;
  return <span className={`${cls}${mono ? " pill-mono" : ""}`}>{children}</span>;
}

/* --- notices -------------------------------------------------------------- */

const NOTICE_ICON = {
  danger: <IconAlert />,
  warn: <IconAlert />,
  ok: <IconCheck />,
  info: <IconInfo />,
  neutral: <IconInfo />,
};

export function Notice(
  { tone = "neutral", children }:
  { tone?: keyof typeof NOTICE_ICON; children: ReactNode },
) {
  if (!children) return null;
  return (
    <div className={tone === "neutral" ? "notice" : `notice notice-${tone}`}>
      {NOTICE_ICON[tone]}
      <div>{children}</div>
    </div>
  );
}

/* --- empty and loading ---------------------------------------------------- */

export function EmptyState(
  { title, icon, children, action }:
  { title: string; icon?: ReactNode; children?: ReactNode; action?: ReactNode },
) {
  return (
    <div className="empty">
      <div className="empty-icon">{icon ?? <IconInbox />}</div>
      <div className="empty-title">{title}</div>
      {children}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function Skeleton({ width = "100%", height = 13 }: { width?: string | number; height?: number }) {
  return <div className="skeleton" style={{ width, height }} />;
}

/** Placeholder rows that occupy the same height the real rows will. */
export function SkeletonRows({ rows = 4, cols = 4 }: { rows?: number; cols?: number }) {
  return (
    <div style={{ padding: "4px 17px 10px" }}>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="row" style={{ padding: "11px 0", gap: 20 }}>
          {Array.from({ length: cols }, (_, c) => (
            <Skeleton key={c} width={c === 0 ? "22%" : `${Math.round(60 / cols)}%`} />
          ))}
        </div>
      ))}
    </div>
  );
}

/* --- table ---------------------------------------------------------------- */

export interface Column<T> {
  key: string;
  header: ReactNode;
  /** "num" right-aligns and uses tabular figures; "right" only right-aligns. */
  align?: "num" | "right";
  cell: (row: T) => ReactNode;
}

/**
 * One table, so loading, empty and populated all look like the same component.
 *
 * `empty` is a node rather than a string because an empty state usually wants
 * to offer the action that would fill it.
 */
export function DataTable<T>(
  { columns, rows, loading, empty, onRowClick, rowKey }:
  {
    columns: Column<T>[];
    rows: T[];
    loading?: boolean;
    empty: ReactNode;
    onRowClick?: (row: T) => void;
    rowKey: (row: T) => string | number;
  },
) {
  if (loading) return <SkeletonRows cols={columns.length} />;
  if (rows.length === 0) return <>{empty}</>;

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.align ?? ""}>{c.header}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className={onRowClick ? "is-clickable" : ""}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
            >
              {columns.map((c) => (
                <td key={c.key} className={c.align ?? ""}>{c.cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* --- stat ----------------------------------------------------------------- */

export function Stat(
  { label, value, meta, icon, tone }:
  {
    label: string; value: ReactNode; meta?: string;
    icon?: ReactNode; tone?: "accent" | "warn";
  },
) {
  // A number counts up; anything else (the "--" of a loading stat, or a
  // relative date) is shown as given.
  const shown = typeof value === "number" || typeof value === "string"
    ? <Figure value={value} />
    : value;
  return (
    <div className={`stat${tone ? ` stat-${tone}` : ""}`}>
      <div className="stat-label">{icon}{label}</div>
      <div className="stat-value">{shown}</div>
      {meta && <div className="stat-meta">{meta}</div>}
    </div>
  );
}

/* --- timeline ------------------------------------------------------------- */

export interface TimelineItem {
  id: string | number;
  when: string;
  title: ReactNode;
  text?: ReactNode;
  tone?: "ok" | "accent" | "danger";
  icon?: ReactNode;
}

export function Timeline({ items }: { items: TimelineItem[] }) {
  return (
    <div className="timeline">
      {items.map((it) => (
        <div key={it.id} className="tl-item">
          <div className="tl-rail">
            <div className={`tl-dot${it.tone ? ` is-${it.tone}` : ""}`}>
              {it.icon ?? <IconCheck />}
            </div>
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="tl-when">{it.when}</div>
            <div className="tl-title">{it.title}</div>
            {it.text && <div className="tl-text">{it.text}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

/* --- modal ---------------------------------------------------------------- */

/**
 * Escape closes, the first focusable element is focused on open, and focus
 * returns to whatever opened it. Not a full focus trap — that wants a library
 * — but enough that the dialog is usable from a keyboard.
 */
export function Modal(
  { title, icon, tone, onClose, children, footer, wide }:
  {
    title: string; icon?: ReactNode; tone?: "warn" | "danger";
    onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean;
  },
) {
  const ref = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    opener.current = document.activeElement;
    ref.current?.querySelector<HTMLElement>(
      "button, input, select, textarea, [tabindex]",
    )?.focus();

    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      (opener.current as HTMLElement | null)?.focus?.();
    };
  }, [onClose]);

  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        className={`modal${wide ? " modal-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        ref={ref}
      >
        <div className="modal-head">
          <div className={`modal-icon${tone ? ` is-${tone}` : ""}`}>{icon ?? <IconShield />}</div>
          <h2>{title}</h2>
          <button className="btn btn-quiet btn-sm" onClick={onClose} aria-label="Close">
            <IconClose />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function ConfirmDialog(
  { title, body, confirmLabel, tone, busy, onConfirm, onCancel }:
  {
    title: string; body: ReactNode; confirmLabel: string;
    tone?: "warn" | "danger"; busy?: boolean;
    onConfirm: () => void; onCancel: () => void;
  },
) {
  return (
    <Modal
      title={title}
      tone={tone}
      icon={tone === "danger" ? <IconAlert /> : <IconShield />}
      onClose={onCancel}
      footer={
        <>
          <button className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
          <button
            className={tone === "danger" ? "btn btn-danger" : "btn btn-primary"}
            onClick={onConfirm}
            disabled={busy}
          >
            {busy ? "Working..." : confirmLabel}
          </button>
        </>
      }
    >
      {body}
    </Modal>
  );
}

/**
 * Initials, where a face would be.
 *
 * One tint for everyone, not a colour derived from the name. A per-name hue
 * looks livelier for about a day, and then two patients on the same screen
 * come out the same shade and the colour starts to look like it means
 * something it does not. Here the shape carries the identity and the colour
 * carries nothing, which is the honest arrangement.
 */
export function Avatar({ name, size = "md" }: { name: string; size?: "sm" | "md" }) {
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("") || "?";
  return <span className="avatar" data-size={size} aria-hidden="true">{initials}</span>;
}
