const KATHMANDU = "Asia/Kathmandu";

export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false, timeZone: KATHMANDU,
  }).format(d);
}

export function formatDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: KATHMANDU,
  }).format(d);
}

/** "in 3 days", "yesterday" -- relative to now, for a records list. */
export function relative(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const days = Math.round((then - Date.now()) / 86_400_000);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (Math.abs(days) < 31) return rtf.format(days, "day");
  return rtf.format(Math.round(days / 30), "month");
}

export function initials(user: { first_name?: string; last_name?: string; username: string }): string {
  const first = user.first_name?.[0] ?? "";
  const last = user.last_name?.[0] ?? "";
  return (first + last || user.username.slice(0, 2)).toUpperCase();
}

export function fullName(user: { first_name?: string; last_name?: string; username: string }): string {
  const name = [user.first_name, user.last_name].filter(Boolean).join(" ");
  return name || user.username;
}

/** "1 240 ms" / "3.4 s" -- latency on this hardware spans both. */
export function duration(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}
