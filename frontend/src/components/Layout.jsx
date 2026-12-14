import React, { useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import { SeverityBadge } from "./ui.jsx";
import { ago } from "../util.js";

const NAV = [
  { to: "/", label: "Overview", end: true },
  { to: "/alerts", label: "Live Alerts" },
  { to: "/hosts", label: "Hosts" },
  { to: "/warnings", label: "Early Warnings" },
  { to: "/auth", label: "Login Activity" },
  { to: "/remediation", label: "Remediation" },
  { to: "/settings", label: "Settings", admin: true },
  { to: "/profile", label: "My Profile" },
];

export default function Layout({ children }) {
  const { user, logout, isAdmin } = useAuth();
  const { active, connected } = useLive();
  const [bellOpen, setBellOpen] = useState(false);
  const navigate = useNavigate();

  const open = active.filter((a) => a.status === "open");
  const urgent = open.filter((a) => a.severity !== "LOW");
  const highs = urgent.filter((a) => a.severity === "HIGH").length;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-dot" /> Anomaly Monitor
        </div>
        <nav>
          {NAV.filter((n) => !n.admin || isAdmin).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {n.label}
              {n.to === "/alerts" && open.length > 0 && <span className="nav-count">{open.length}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <span className={`dot ${connected ? "dot-on" : "dot-off"}`} /> {connected ? "Live" : "Reconnecting…"}
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="topbar-title">Real-Time Anomaly Detection</div>
          <div className="topbar-right">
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
                      <span className="bell-text">
                        <b>{a.host_id}</b> · {a.anomaly_type} · {ago(a.last_seen)}
                      </span>
                    </button>
                  ))}
                  <Link className="bell-all" to="/alerts" onClick={() => setBellOpen(false)}>See all alerts</Link>
                </div>
              )}
            </div>
            <span className="user-chip">
              {user.name} <small>({user.role})</small>
            </span>
            <button className="btn btn-ghost" onClick={logout}>Log out</button>
          </div>
        </header>

        {urgent.length > 0 && (
          <Link to="/alerts" className={`alert-bar ${highs ? "alert-bar-high" : "alert-bar-medium"}`}>
            {highs > 0 ? `${highs} HIGH` : ""}
            {highs > 0 && urgent.length - highs > 0 ? " and " : ""}
            {urgent.length - highs > 0 ? `${urgent.length - highs} MEDIUM` : ""} alert
            {urgent.length > 1 ? "s" : ""} need attention. Click to review and acknowledge.
          </Link>
        )}

        <main className="content">{children}</main>
      </div>
    </div>
  );
}
