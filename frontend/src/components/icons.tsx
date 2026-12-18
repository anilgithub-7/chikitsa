/** Inline icons: 1.5px stroke, 16px grid, currentColor. */
const base = {
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  viewBox: "0 0 24 24",
};

export const IconDashboard = () => (
  <svg {...base}><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></svg>
);
export const IconChat = () => (
  <svg {...base}><path d="M21 11.5a8.4 8.4 0 0 1-9 8.4 9 9 0 0 1-3.6-.7L3 21l1.8-5A8.4 8.4 0 1 1 21 11.5Z" /></svg>
);
export const IconRecords = () => (
  <svg {...base}><path d="M8 3h8a2 2 0 0 1 2 2v16l-6-3-6 3V5a2 2 0 0 1 2-2Z" /><path d="M9 8h6M9 12h4" /></svg>
);
export const IconDirectory = () => (
  <svg {...base}><circle cx="9" cy="8" r="3.2" /><path d="M3.5 20a5.5 5.5 0 0 1 11 0" /><path d="M17 11h4M19 9v4" /></svg>
);
export const IconLogout = () => (
  <svg {...base}><path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3" /><path d="m16 16 4-4-4-4M20 12H10" /></svg>
);
export const IconSend = () => (
  <svg {...base}><path d="M4 12 20 4l-4 16-4-6-8-2Z" /></svg>
);
export const IconShield = () => (
  <svg {...base}><path d="M12 3 5 6v6c0 4.2 2.9 7.9 7 9 4.1-1.1 7-4.8 7-9V6l-7-3Z" /><path d="m9 12 2 2 4-4" /></svg>
);
export const IconLock = () => (
  <svg {...base}><rect x="4" y="10" width="16" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></svg>
);
export const IconTool = () => (
  <svg {...base}><path d="M14.7 6.3a4 4 0 0 0 5 5L15 16l-3.5 3.5a2.1 2.1 0 0 1-3-3L12 13l-6-6a2 2 0 0 1 0-3l3 3" /></svg>
);
export const IconSun = () => (
  <svg {...base}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>
);
export const IconMoon = () => (
  <svg {...base}><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" /></svg>
);
export const IconCalendar = () => (
  <svg {...base}><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18M8 3v4M16 3v4" /></svg>
);

// --- added for the role-split UI ------------------------------------------

export const IconQueue = () => (
  <svg {...base}><path d="M4 7h16M4 12h16M4 17h10" /><circle cx="19.5" cy="17" r="2" /></svg>
);
export const IconPatients = () => (
  <svg {...base}><circle cx="8.5" cy="8" r="3.2" /><path d="M3 20a5.5 5.5 0 0 1 11 0" /><circle cx="17" cy="9.5" r="2.4" /><path d="M15 20a4 4 0 0 1 6-3.4" /></svg>
);
export const IconStethoscope = () => (
  <svg {...base}><path d="M6 3v5a4 4 0 0 0 8 0V3" /><path d="M10 12v2a5 5 0 0 0 5 5 4 4 0 0 0 4-4v-1" /><circle cx="19" cy="11" r="2" /><path d="M4 3h3M13 3h3" /></svg>
);
export const IconPill = () => (
  <svg {...base}><rect x="2.5" y="8.5" width="19" height="7" rx="3.5" transform="rotate(-45 12 12)" /><path d="m9 9 6 6" /></svg>
);
export const IconNotes = () => (
  <svg {...base}><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" /></svg>
);
export const IconCheck = () => (
  <svg {...base}><path d="m4.5 12.5 5 5 10-11" /></svg>
);
export const IconClose = () => (
  <svg {...base}><path d="m6 6 12 12M18 6 6 18" /></svg>
);
export const IconAlert = () => (
  <svg {...base}><path d="M12 3.5 2.8 19.5h18.4L12 3.5Z" /><path d="M12 10v4M12 17h.01" /></svg>
);
export const IconInfo = () => (
  <svg {...base}><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
);
export const IconInbox = () => (
  <svg {...base}><path d="M3 13h5l1.5 3h5L16 13h5" /><path d="M5.5 5h13l2.5 8v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5l2.5-8Z" /></svg>
);
export const IconClock = () => (
  <svg {...base}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3.2 2" /></svg>
);
export const IconBan = () => (
  <svg {...base}><circle cx="12" cy="12" r="9" /><path d="m5.6 5.6 12.8 12.8" /></svg>
);
export const IconPlus = () => (
  <svg {...base}><path d="M12 5v14M5 12h14" /></svg>
);
export const IconBack = () => (
  <svg {...base}><path d="M10 6 4 12l6 6" /><path d="M4 12h16" /></svg>
);
export const IconHistory = () => (
  <svg {...base}><path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1M3.5 4.5V9h4.5" /><path d="M12 8v4.5l3 1.8" /></svg>
);
export const IconTrash = () => (
  <svg {...base}><path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" /><path d="M6 7l1 13h10l1-13" /></svg>
);
