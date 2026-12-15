import type { ReactNode } from "react";

export function Page(
  { title, note, actions, children }:
  { title: string; note?: string; actions?: ReactNode; children: ReactNode },
) {
  return (
    <>
      <header className="topbar">
        <h1>{title}</h1>
        {note && <span className="page-note">{note}</span>}
        {actions && <div className="topbar-actions">{actions}</div>}
      </header>
      <div className="content">{children}</div>
    </>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-title">{title}</div>
      {children}
    </div>
  );
}

export function StatusTag({ status }: { status: string }) {
  const label = status === "no_show" ? "No show" : status[0].toUpperCase() + status.slice(1);
  return (
    <span className={`tag is-${status}`}>
      <span className="tag-dot" />{label}
    </span>
  );
}
