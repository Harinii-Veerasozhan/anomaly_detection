import React, { useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import { SeverityBadge } from "./ui.jsx";
import { ago } from "../util.js";

// One slim bar across the top. No side panels.
const NAV = [
  { to: "/", label: "Live", end: true },
  { to: "/alerts", label: "Alerts", count: true },
  { to: "/machines", label: "Machines" },
  { to: "/logins", label: "Logins" },
  { to: "/response", label: "Response" },
  { to: "/settings", label: "Settings", admin: true },
];

export default function Layout({ children }) {
  const { user, logout, isAdmin } = useAuth();
  const { active, connected } = useLive();
  const [bellOpen, setBellOpen] = useState(false);
  const navigate = useNavigate();

  const open = active.filter((a) => a.status === "open");
  const urgent = open.filter((a) => a.severity !== "LOW");
  const highs = urgent.filter((a) => a.severity === "HIGH").length;
  const meds = urgent.length - highs;

  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand"><span className="brand-dot" /> Anomaly Monitor</Link>
        <nav className="topnav">
          {NAV.filter((n) => !n.admin || isAdmin).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {n.label}
              {n.count && open.length > 0 && <span className="nav-count">{open.length}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="topbar-right">
          <span className="live-pill"><span className={`dot ${connected ? "dot-on" : "dot-off"}`} />{connected ? "LIVE" : "Reconnecting"}</span>
          <div className="bell-wrap">
            <button className="bell" onClick={() => setBellOpen((o) => !o)} title="Open alerts">
              🔔{open.length > 0 && <span className="bell-count">{open.length}</span>}
            </button>
            {bellOpen && (
              <div className="bell-menu" onMouseLeave={() => setBellOpen(false)}>
                <div className="bell-head">Open alerts</div>
                {open.length === 0 && <div className="bell-empty">Nothing open. All quiet.</div>}
                {open.slice(0, 8).map((a) => (
                  <button key={a.id} className="bell-item" onClick={() => { setBellOpen(false); navigate("/alerts"); }}>
                    <SeverityBadge severity={a.severity} predicted={a.predicted} />
                    <span className="bell-text"><b>{a.host_id}</b> · {a.anomaly_type} · {ago(a.last_seen)}</span>
                  </button>
                ))}
                <Link className="bell-all" to="/alerts" onClick={() => setBellOpen(false)}>See all alerts</Link>
              </div>
            )}
          </div>
          <Link to="/profile" className="user-chip"><b>{user.name}</b> · {user.role}</Link>
          <button className="btn btn-ghost btn-small" onClick={logout}>Log out</button>
        </div>
      </header>

      {urgent.length > 0 && (
        <Link to="/alerts" className={`alert-bar ${highs ? "alert-bar-high" : "alert-bar-medium"}`}>
          ⚠ {highs > 0 ? `${highs} HIGH` : ""}{highs > 0 && meds > 0 ? " and " : ""}{meds > 0 ? `${meds} MEDIUM` : ""} alert
          {urgent.length > 1 ? "s" : ""} need attention. Click to review.
        </Link>
      )}

      <main className="content">{children}</main>
    </div>
  );
}
