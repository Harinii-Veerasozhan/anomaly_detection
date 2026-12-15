import React from "react";
import { Link, NavLink } from "react-router-dom";
import { useAuth } from "../auth.jsx";

// One slim bar across the top. No side panels.
const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/alerts", label: "Alerts" },
  { to: "/data", label: "Data" },
  { to: "/settings", label: "Settings" },
];

export default function Layout({ children }) {
  const { user, logout } = useAuth();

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
          <Link to="/profile" className="user-chip"><b>{user.name}</b></Link>
          <button className="btn btn-ghost btn-small" onClick={logout}>Log out</button>
        </div>
      </header>

      <main className="content">{children}</main>
    </div>
  );
}
