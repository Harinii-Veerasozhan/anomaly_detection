import React from "react";
import { Link, NavLink } from "react-router-dom";
import toast from "react-hot-toast";
import { useAuth } from "../auth.jsx";

const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/alerts", label: "Alerts" },
  { to: "/reports", label: "Reports" },
];

export default function Layout({ children }) {
  const { user, logout } = useAuth();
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
          <Link to="/settings" className="settings-link" aria-label="Settings" title="Settings">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Zm9 4.7v-2.4l-2.2-.7a7.1 7.1 0 0 0-.7-1.6l1.1-2-1.7-1.7-2 1.1a7.1 7.1 0 0 0-1.6-.7L13.2 3h-2.4l-.7 2.2a7.1 7.1 0 0 0-1.6.7l-2-1.1-1.7 1.7 1.1 2a7.1 7.1 0 0 0-.7 1.6L3 10.8v2.4l2.2.7a7.1 7.1 0 0 0 .7 1.6l-1.1 2 1.7 1.7 2-1.1a7.1 7.1 0 0 0 1.6.7l.7 2.2h2.4l.7-2.2a7.1 7.1 0 0 0 1.6-.7l2 1.1 1.7-1.7-1.1-2a7.1 7.1 0 0 0 .7-1.6L21 13.2Z" /></svg>
          </Link>
          <span className="user-chip"><b>{user.name}</b></span>
          <button className="btn btn-ghost btn-small" onClick={handleLogout}>Log out</button>
        </div>
      </header>

      <main className="content">{children}</main>
    </div>
  );
}
