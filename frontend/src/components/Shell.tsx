import { NavLink, Outlet } from "react-router-dom";
import { useEffect, useState } from "react";
import { useAuth } from "../lib/auth";
import { fullName, initials } from "../lib/format";
import {
  IconChat, IconDashboard, IconDirectory, IconLogout, IconMoon, IconRecords, IconSun,
} from "./icons";

export default function Shell() {
  const { user, signOut } = useAuth();
  const [theme, setTheme] = useState(
    () => localStorage.getItem("chikitsa.theme") ?? "light",
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("chikitsa.theme", theme);
  }, [theme]);

  if (!user) return null;

  return (
    <div className="shell">
      <nav className="sidebar">
        <div className="brand">
          <div className="brand-mark">च</div>
          <div>
            <div className="brand-name">chikitsa</div>
            <div className="brand-sub">Records assistant</div>
          </div>
        </div>

        <div className="nav">
          <div className="nav-label">Clinic</div>
          <NavLink to="/" end className="nav-item"><IconDashboard />Overview</NavLink>
          <NavLink to="/assistant" className="nav-item"><IconChat />Assistant</NavLink>
          <NavLink to="/records" className="nav-item"><IconRecords />My records</NavLink>
          <NavLink to="/directory" className="nav-item"><IconDirectory />Find a doctor</NavLink>
        </div>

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
              className="btn btn-quiet"
              onClick={() => setTheme(theme === "light" ? "dark" : "light")}
              aria-label={theme === "light" ? "Switch to dark" : "Switch to light"}
            >
              {theme === "light" ? <IconMoon /> : <IconSun />}
              {theme === "light" ? "Dark" : "Light"}
            </button>
            <button className="btn btn-quiet" onClick={() => void signOut()}>
              <IconLogout />Sign out
            </button>
          </div>
        </div>
      </nav>

      <main className="main"><Outlet /></main>
    </div>
  );
}
