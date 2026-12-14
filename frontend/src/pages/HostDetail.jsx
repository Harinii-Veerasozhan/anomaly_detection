import React, { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote, SeverityBadge } from "../components/ui.jsx";
import { ago, fmtTime, usePoll } from "../util.js";

function Chart({ data, lines, unit, limit, height = 220 }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} />
        <XAxis dataKey="time" fontSize={11} minTickGap={40} />
        <YAxis fontSize={11} unit={unit} />
        <Tooltip />
        <Legend />
        {limit != null && <ReferenceLine y={limit} stroke="#dc2626" strokeDasharray="4 4" label={{ value: "limit", fontSize: 11, fill: "#dc2626" }} />}
        {lines.map(([key, name, color]) => (
          <Line key={key} type="monotone" dataKey={key} name={name} stroke={color} dot={false} isAnimationActive={false} strokeWidth={2} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export default function HostDetail() {
  const { hostId } = useParams();
  const { version } = useLive();
  const [minutes, setMinutes] = useState(30);
  const metrics = usePoll(() => api(`/metrics/${hostId}?minutes=${minutes}`), 5000, [hostId, minutes]);
  const settings = usePoll(() => api("/settings"), 60000);
  const alerts = usePoll(() => api(`/alerts?status=all&host_id=${hostId}&limit=20`), 15000, [hostId, version]);

  const limits = Object.fromEntries((settings.data || []).map((s) => [s.name, s.value]));
  const data = (metrics.data || []).map((m) => ({ ...m, time: fmtTime(m.ts) }));
  const last = data[data.length - 1];

  return (
    <div className="page">
      <div className="toolbar">
        <h1><Link to="/hosts" className="muted">Hosts</Link> / {hostId}</h1>
        <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
          <option value={10}>Last 10 min</option>
          <option value={30}>Last 30 min</option>
          <option value={60}>Last hour</option>
          <option value={360}>Last 6 hours</option>
          <option value={1440}>Last 24 hours</option>
        </select>
      </div>
      <ErrorNote error={metrics.error} />
      {last && <p className="muted small">Last reading {ago(last.ts)} · {last.process_count} processes · busiest: {last.top_process || "-"}</p>}
      {data.length === 0 ? <Card><Empty>No readings in this period. Is the agent running on {hostId}?</Empty></Card> : (
        <div className="grid-2">
          <Card title="CPU, memory and disk (%)">
            <Chart data={data} unit="%" limit={limits.cpu}
                   lines={[["cpu", "CPU", "#2563eb"], ["mem", "Memory", "#7c3aed"], ["disk", "Disk", "#059669"]]} />
          </Card>
          <Card title="Response time (ms)">
            <Chart data={data} unit="" limit={limits.resp_ms} lines={[["resp_ms", "Response ms", "#ea580c"]]} />
          </Card>
          <Card title="Error log lines per minute">
            <Chart data={data} unit="" limit={limits.error_count} lines={[["error_count", "Errors/min", "#dc2626"]]} />
          </Card>
          <Card title="Network (KB/s)">
            <Chart data={data} unit="" lines={[["net_in", "In", "#0891b2"], ["net_out", "Out", "#65a30d"]]} />
          </Card>
        </div>
      )}
      <Card title="Recent alerts on this host">
        {!alerts.data || alerts.data.length === 0 ? <Empty>No alerts for this host.</Empty> : (
          <table className="table">
            <thead><tr><th>Severity</th><th>Problem</th><th>Explanation</th><th>Status</th><th>Last seen</th></tr></thead>
            <tbody>
              {alerts.data.map((a) => (
                <tr key={a.id}>
                  <td><SeverityBadge severity={a.severity} predicted={a.predicted} /></td>
                  <td>{a.anomaly_type}</td>
                  <td className="explain">{a.explanation}</td>
                  <td>{a.status}</td>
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
