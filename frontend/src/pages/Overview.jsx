import React from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote, SeverityBadge, Stat } from "../components/ui.jsx";
import { ago, num, usePoll } from "../util.js";

const COLORS = { high: "#dc2626", medium: "#f59e0b", low: "#eab308" };

export default function Overview() {
  const { version, active } = useLive();
  const { data, error } = usePoll(() => api("/overview"), 10000, [version]);
  const hosts = usePoll(() => api("/hosts"), 5000, [version]);

  const openHigh = active.filter((a) => a.severity === "HIGH").length;
  const openMed = active.filter((a) => a.severity === "MEDIUM").length;
  const warnings = active.filter((a) => a.predicted).length;
  const chart = (data?.by_hour || []).map((r) => ({
    hour: new Date(r.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    HIGH: r.high, MEDIUM: r.medium, LOW: r.low,
  }));

  return (
    <div className="page">
      <h1>Overview</h1>
      <ErrorNote error={error} />
      <div className="stats">
        <Stat label="Hosts online" value={data ? `${data.hosts.online} / ${data.hosts.total}` : "-"}
              sub={data?.hosts.learning ? `${data.hosts.learning} still learning` : "all baselines learned"} />
        <Stat label="Open HIGH alerts" value={openHigh} tone={openHigh ? "high" : null} />
        <Stat label="Open MEDIUM alerts" value={openMed} tone={openMed ? "medium" : null} />
        <Stat label="Early warnings" value={warnings} tone={warnings ? "low" : null} />
        <Stat label="Anomalies today" value={data?.anomalies_today} />
        <Stat label="Failed logins (24 h)" value={data?.logins_24h?.failed}
              sub={data ? `${data.logins_24h.ok} successful` : null} />
      </div>

      <div className="grid-2">
        <Card title="Anomalies per hour (last 24 h)">
          {chart.length === 0 ? <Empty>No anomalies in the last 24 hours.</Empty> : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={chart}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="hour" fontSize={12} />
                <YAxis allowDecimals={false} fontSize={12} />
                <Tooltip />
                <Legend />
                <Bar dataKey="HIGH" stackId="a" fill={COLORS.high} />
                <Bar dataKey="MEDIUM" stackId="a" fill={COLORS.medium} />
                <Bar dataKey="LOW" stackId="a" fill={COLORS.low} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>

        <Card title="Hosts" actions={<Link to="/hosts">Manage</Link>}>
          {!hosts.data ? <Empty>Loading…</Empty> : hosts.data.filter((h) => h.host_id !== "dashboard").length === 0 ? (
            <Empty>No machine data yet. Start the project with bash run.sh to detect this machine automatically.</Empty>
          ) : (
            <table className="table">
              <thead><tr><th>Host</th><th>Status</th><th>CPU</th><th>Mem</th><th>Disk</th><th>Alerts</th></tr></thead>
              <tbody>
                {hosts.data.filter((h) => h.host_id !== "dashboard").map((h) => (
                  <tr key={h.host_id}>
                    <td><Link to={`/hosts/${h.host_id}`}>{h.host_id}</Link></td>
                    <td>
                      <span className={`dot ${h.online ? "dot-on" : "dot-off"}`} /> {h.online ? (h.baseline_ready ? "online" : "learning") : `offline (${ago(h.last_seen)})`}
                    </td>
                    <td>{num(h.cpu)}%</td><td>{num(h.mem)}%</td><td>{num(h.disk)}%</td>
                    <td>{h.open_alerts > 0 ? <b className="text-high">{h.open_alerts}</b> : 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      <Card title="Latest open alerts" actions={<Link to="/alerts">All alerts</Link>}>
        {active.length === 0 ? <Empty>No open alerts. Everything looks normal.</Empty> : (
          <table className="table">
            <thead><tr><th>Severity</th><th>Host</th><th>Problem</th><th>Explanation</th><th>Last seen</th></tr></thead>
            <tbody>
              {active.slice(0, 8).map((a) => (
                <tr key={a.id}>
                  <td><SeverityBadge severity={a.severity} predicted={a.predicted} /></td>
                  <td>{a.host_id}</td>
                  <td>{a.anomaly_type}</td>
                  <td className="explain">{a.explanation}</td>
                  <td>{ago(a.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
