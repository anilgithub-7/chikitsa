import { NavLink, Outlet } from "react-router-dom";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../lib/auth";
import { fullName, initials } from "../lib/format";
import { api, type Appointment, type Paged } from "../lib/api";
import {
  IconBack, IconChat, IconDashboard, IconDirectory, IconLogout, IconMoon,
  IconPatients, IconQueue, IconRecords, IconSun,
} from "./icons";

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  /** Shown as a badge. Only the queue has one, and only when it is non-zero. */
  count?: number;
}

/**
 * The navigation *is* the role separation, as far as the person using it is
 * concerned. It is derived from `user.role` rather than rendered in full and
 * hidden with CSS, because a hidden link is still a link.
 *
 * None of this is a security boundary. Every route below is also scoped
 * server-side, and a doctor-only endpoint answers 404 to a patient whether or
 * not the nav ever offered it. This decides what is *useful* to show, not
 * what is permitted.
 */
function navFor(role: string, queueCount: number): { label: string; items: NavItem[] }[] {
  if (role === "doctor") {
    return [{
      label: "Clinic",
      items: [
        { to: "/", label: "Today", icon: <IconQueue />, count: queueCount },
        { to: "/patients", label: "Patients", icon: <IconPatients /> },
        { to: "/assistant", label: "Assistant", icon: <IconChat /> },
        { to: "/directory", label: "Directory", icon: <IconDirectory /> },
      ],
    }];
  }
  if (role === "admin") {
    return [{
      label: "Clinic",
      items: [
        { to: "/", label: "Overview", icon: <IconDashboard /> },
        { to: "/patients", label: "Patients", icon: <IconPatients /> },
        { to: "/assistant", label: "Assistant", icon: <IconChat /> },
        { to: "/directory", label: "Directory", icon: <IconDirectory /> },
      ],
    }];
  }
  return [{
    label: "You",
    items: [
      { to: "/", label: "Overview", icon: <IconDashboard /> },
      { to: "/assistant", label: "Assistant", icon: <IconChat /> },
      { to: "/records", label: "My records", icon: <IconRecords /> },
      { to: "/directory", label: "Find a doctor", icon: <IconDirectory /> },
    ],
  }];
}

const SUBTITLE: Record<string, string> = {
  doctor: "Clinician",
  admin: "Administrator",
  patient: "Records assistant",
};

export default function Shell() {
  const { user, signOut } = useAuth();
  const [theme, setTheme] = useState(
    () => localStorage.getItem("chikitsa.theme") ?? "light",
  );
  const [queueCount, setQueueCount] = useState(0);
  const [tight, setTight] = useState(
    () => localStorage.getItem("chikitsa.sidebar") === "tight",
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("chikitsa.theme", theme);
  }, [theme]);

  useEffect(() => {
    localStorage.setItem("chikitsa.sidebar", tight ? "tight" : "wide");
  }, [tight]);

  useEffect(() => {
    if (user?.role !== "doctor") return;
    api.get<Paged<Appointment>>("/api/queue/")
      .then((p) => setQueueCount(p.count))
      .catch(() => undefined);
  }, [user?.role]);

  if (!user) return null;

  const groups = navFor(user.role, queueCount);

  return (
    <div className={`shell${tight ? " is-tight" : ""}`}>
      <nav className="sidebar" style={{ position: "sticky" }}>
        <button
          className="collapse-btn"
          onClick={() => setTight(!tight)}
          aria-label={tight ? "Expand the sidebar" : "Collapse the sidebar"}
          title={tight ? "Expand" : "Collapse"}
          style={tight ? { transform: "rotate(180deg)" } : undefined}
        >
          <IconBack />
        </button>
        <div className="brand">
          <div className="brand-mark">च</div>
          <div style={{ minWidth: 0 }}>
            <div className="brand-name">chikitsa</div>
            <div className="brand-sub">{SUBTITLE[user.role] ?? "Clinic"}</div>
          </div>
        </div>

        {groups.map((group) => (
          <div className="nav" key={group.label}>
            <div className="nav-label">{group.label}</div>
            {group.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.to === "/"} className="nav-item">
                {item.icon}
                <span>{item.label}</span>
                {item.count ? <span className="nav-count">{item.count}</span> : null}
              </NavLink>
            ))}
          </div>
        ))}

        <div className="sidebar-foot">
          <div className="whoami">
            <div className="avatar">{initials(user)}</div>
            <div style={{ minWidth: 0 }}>
              <div className="whoami-name">{fullName(user)}</div>
              <div className="whoami-role">{user.role}</div>
            </div>
          </div>
          <div style={{ display: "flex", gap: 2 }}>
            <button
              className="btn btn-quiet btn-sm"
              onClick={() => setTheme(theme === "light" ? "dark" : "light")}
              aria-label={theme === "light" ? "Switch to dark" : "Switch to light"}
            >
              {theme === "light" ? <IconMoon /> : <IconSun />}
              <span>{theme === "light" ? "Dark" : "Light"}</span>
            </button>
            <button className="btn btn-quiet btn-sm" onClick={() => void signOut()}
                    aria-label="Sign out">
              <IconLogout /><span>Sign out</span>
            </button>
          </div>
        </div>
      </nav>

      <main className="main"><Outlet /></main>
    </div>
  );
}
