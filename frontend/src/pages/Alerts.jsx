import React, { useCallback, useEffect, useState } from "react";
import toast from "react-hot-toast";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Empty, ErrorNote, SeverityBadge, StatusBadge } from "../components/ui.jsx";
import { fmtDateTime, usePoll } from "../util.js";
import "./Alerts.css";

const PAGE_SIZE = 20;

export default function Alerts() {
  const { version, bump } = useLive();
  const [status, setStatus] = useState("active");
  const [severity, setSeverity] = useState("");
  const [items, setItems] = useState([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const summary = usePoll(() => api("/alerts/summary"), 15000, [version]);
  const system = usePoll(() => api("/system"), 60000);
  const hostId = system.data?.host_id;

  const loadPage = useCallback(async (offset, append) => {
    setLoading(true);
    setError("");
    const params = new URLSearchParams({ status, limit: String(PAGE_SIZE), offset: String(offset) });
    if (severity) params.set("severity", severity);
    try {
      const rows = await api(`/alerts?${params}`);
      setItems((current) => {
        if (!append) return rows;
        const byId = new Map(current.map((alert) => [alert.id, alert]));
        rows.forEach((alert) => byId.set(alert.id, alert));
        return [...byId.values()];
      });
      setHasMore(rows.length === PAGE_SIZE);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [status, severity]);

  useEffect(() => {
    setItems([]);
    setHasMore(false);
    loadPage(0, false);
  }, [loadPage, version]);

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
    <div className="alerts-page">
      <header className="alerts-header"><h1>Alerts</h1></header>

      <section className="alerts-stats" aria-label="Alert summary">
        <article className="alerts-stat"><span>Open</span><strong>{summary.data?.open ?? "—"}</strong></article>
        <article className="alerts-stat"><span>Acknowledged</span><strong>{summary.data?.acknowledged ?? "—"}</strong></article>
        <article className="alerts-stat"><span>Resolved today</span><strong>{summary.data?.resolved_today ?? "—"}</strong></article>
      </section>

      <section className="alerts-filters" aria-label="Filter alerts">
        <div className="alerts-chip-group" aria-label="Severity">
          {[["", "All"], ["HIGH", "High"], ["MEDIUM", "Medium"], ["LOW", "Low"]].map(([value, label]) => (
            <button key={label} type="button" className={severity === value ? "selected" : ""}
              aria-pressed={severity === value} onClick={() => setSeverity(value)}>{label}</button>
          ))}
        </div>
        <div className="alerts-chip-group" aria-label="Status">
          {[["active", "Open"], ["resolved", "Resolved"]].map(([value, label]) => (
            <button key={value} type="button" className={status === value ? "selected" : ""}
              aria-pressed={status === value} onClick={() => setStatus(value)}>{label}</button>
          ))}
        </div>
      </section>

      <ErrorNote error={system.error || summary.error || error} />
      {loading && items.length === 0 && <div className="alerts-card"><Empty>Loading alerts…</Empty></div>}
      {!loading && items.length === 0 && !error && (
        <div className="alerts-card"><Empty>No alerts match these filters.</Empty></div>
      )}
      <div className="alerts-list">
        {items.map((alert) => (
          <article className="alerts-card" key={alert.id}>
            <div className="alert-card-title">
              <SeverityBadge severity={alert.severity} predicted={alert.predicted} />
              <h2>{alert.anomaly_type}</h2>
              <StatusBadge status={alert.status} />
            </div>
            <div className="alert-machine"><span>Machine</span><strong>{alert.hostname || alert.host_id}</strong></div>
            <p className="alert-explanation">{alert.explanation}</p>
            <div className="alert-card-meta">
              <span><b>First seen</b>{fmtDateTime(alert.first_seen)}</span>
              <span><b>Last seen</b>{fmtDateTime(alert.last_seen)}</span>
              <span><b>Repeats</b>{alert.repeat_count}</span>
            </div>
            {alert.status !== "resolved" && (
              <div className="alert-actions">
                {alert.status === "open" && <button className="btn" onClick={() => act(alert.id, "ack")}>Acknowledge</button>}
                <button className="btn btn-primary" onClick={() => act(alert.id, "resolve")}>Resolve</button>
              </div>
            )}
          </article>
        ))}
      </div>
      {hasMore && (
        <button className="btn alerts-load-more" disabled={loading} onClick={() => loadPage(items.length, true)}>
          {loading ? "Loading…" : "Load more"}
        </button>
      )}
    </div>
  );
}
