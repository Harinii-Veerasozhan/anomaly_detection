import React, { useState } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote, SeverityBadge, StatusBadge } from "../components/ui.jsx";
import { fmtDateTime, usePoll } from "../util.js";

export default function Alerts() {
  const { isAdmin } = useAuth();
  const { version, bump } = useLive();
  const [status, setStatus] = useState("active");
  const [severity, setSeverity] = useState("");
  const [view, setView] = useState("alerts");

  const alerts = usePoll(
    () => api(`/alerts?status=${status}${severity ? `&severity=${severity}` : ""}&limit=300`),
    15000, [version, status, severity]);
  const anomalies = usePoll(
    () => (view === "anomalies" ? api(`/anomalies?limit=300${severity ? `&severity=${severity}` : ""}`) : Promise.resolve(null)),
    15000, [version, view, severity]);

  const act = async (id, action) => {
    try {
      await api(`/alerts/${id}/${action}`, { method: "POST" });
      toast.success(action === "ack" ? "Alert acknowledged" : "Alert resolved");
      bump();
    } catch (e) {
      toast.error(e.message);
    }
  };

  return (
    <div className="page">
      <div className="toolbar">
        <h1>Alerts</h1>
        <Link to="/logins">Login activity</Link>
        <Link to="/response">Response log (actions and SMS)</Link>
      </div>
      <div className="toolbar">
        <div className="tabs">
          <button className={view === "alerts" ? "tab active" : "tab"} onClick={() => setView("alerts")}>Alerts</button>
          <button className={view === "anomalies" ? "tab active" : "tab"} onClick={() => setView("anomalies")}>Every detection</button>
        </div>
        {view === "alerts" && (
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="active">Open + acknowledged</option>
            <option value="open">Open only</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="resolved">Resolved</option>
            <option value="all">All</option>
          </select>
        )}
        <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
          <option value="">All severities</option>
          <option value="HIGH">HIGH</option>
          <option value="MEDIUM">MEDIUM</option>
          <option value="LOW">LOW</option>
        </select>
      </div>

      {view === "alerts" ? (
        <Card>
          <ErrorNote error={alerts.error} />
          {!alerts.data ? <Empty>Loading…</Empty> : alerts.data.length === 0 ? <Empty>No alerts match this filter.</Empty> : (
            <table className="table">
              <thead>
                <tr><th>Severity</th><th>Host</th><th>Problem</th><th>Explanation</th><th>First / last seen</th>
                  <th>Repeats</th><th>Status</th><th>SMS</th>{isAdmin && <th>Action</th>}</tr>
              </thead>
              <tbody>
                {alerts.data.map((a) => (
                  <tr key={a.id} className={a.status === "open" ? `row-${a.severity.toLowerCase()}` : ""}>
                    <td><SeverityBadge severity={a.severity} predicted={a.predicted} /></td>
                    <td>{a.host_id}</td>
                    <td>{a.anomaly_type}</td>
                    <td className="explain">{a.explanation}{a.remediated && <div className="tiny muted">Simulated remediation recorded</div>}</td>
                    <td className="nowrap">{fmtDateTime(a.first_seen)}<br /><span className="muted">{fmtDateTime(a.last_seen)}</span></td>
                    <td>{a.repeat_count}</td>
                    <td>
                      <StatusBadge status={a.status} />
                      {a.ack_by_name && <div className="tiny muted">by {a.resolved_by_name || a.ack_by_name}</div>}
                    </td>
                    <td>{a.sms_sent ? "sent" : "-"}</td>
                    {isAdmin && (
                      <td className="nowrap">
                        {a.status === "open" && <button className="btn btn-small" onClick={() => act(a.id, "ack")}>Acknowledge</button>}
                        {a.status !== "resolved" && <button className="btn btn-small btn-primary" onClick={() => act(a.id, "resolve")}>Resolve</button>}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      ) : (
        <Card title="Every detection (each reading that was flagged)">
          {!anomalies.data ? <Empty>Loading…</Empty> : anomalies.data.length === 0 ? <Empty>No detections yet.</Empty> : (
            <table className="table">
              <thead><tr><th>Time</th><th>Severity</th><th>Host</th><th>Source</th><th>ML</th><th>Rule</th><th>Top feature</th><th>z</th><th>Explanation</th></tr></thead>
              <tbody>
                {anomalies.data.map((a) => (
                  <tr key={a.id}>
                    <td className="nowrap">{fmtDateTime(a.ts)}</td>
                    <td><SeverityBadge severity={a.severity} predicted={a.predicted} /></td>
                    <td>{a.host_id}</td>
                    <td>{a.log_type}</td>
                    <td>{a.ml_flag ? "yes" : "-"}</td>
                    <td>{a.rule_flag ? "yes" : "-"}</td>
                    <td>{a.top_feature || "-"}</td>
                    <td>{a.z_score != null ? Number(a.z_score).toFixed(1) : "-"}</td>
                    <td className="explain">{a.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  );
}
