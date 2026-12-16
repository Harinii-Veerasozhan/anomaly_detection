import React, { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import toast from "react-hot-toast";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";

// One slim bar across the top. No side panels.
const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/alerts", label: "Alerts" },
  { to: "/reports", label: "Reports" },
  { to: "/settings", label: "Settings" },
];

export default function Layout({ children }) {
  const { user, logout } = useAuth();
  const { active } = useLive();
  const [bellOpen, setBellOpen] = useState(false);
  const openCount = active.filter((alert) => alert.status === "open").length;
  const handleLogout = async () => {
    try {
      await logout();
    } catch (error) {
      toast.error(`Could not record logout: ${error.message}`);
    }
  };

  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand"><span className="brand-dot" /> Anomaly Monitor</Link>
        <nav className="topnav">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="topbar-right">
          <div className="bell-wrap">
            <button
              className="bell"
              type="button"
              aria-label={`Active alerts: ${openCount}`}
              aria-expanded={bellOpen}
              onClick={() => setBellOpen((open) => !open)}
            >
              🔔
              {openCount > 0 && <span className="bell-count">{openCount}</span>}
            </button>
            {bellOpen && (
              <div className="bell-menu">
                <div className="bell-head">Active alerts ({active.length})</div>
                {active.length === 0
                  ? <div className="bell-empty">No active alerts.</div>
                  : active.slice(0, 5).map((alert) => (
                    <Link
                      key={alert.id}
                      to="/alerts"
                      className="bell-item"
                      onClick={() => setBellOpen(false)}
                    >
                      <b>{alert.severity}</b>
                      <span className="bell-text">{alert.hostname || alert.host_id}: {alert.anomaly_type}</span>
                    </Link>
                  ))}
                <Link to="/alerts" className="bell-all" onClick={() => setBellOpen(false)}>View all alerts</Link>
              </div>
            )}
          </div>
          <span className="user-chip"><b>{user.name}</b></span>
          <button className="btn btn-ghost btn-small" onClick={handleLogout}>Log out</button>
        </div>
      </header>

      <main className="content">{children}</main>
    </div>
  );
}
