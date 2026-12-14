import React, { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote } from "../components/ui.jsx";
import { ago, fmtDateTime, fmtTime, usePoll } from "../util.js";

export default function AuthActivity() {
  const { version } = useLive();
  const [failedOnly, setFailedOnly] = useState(false);
  const summary = usePoll(() => api("/auth-summary"), 10000, [version]);
  const events = usePoll(() => api(`/auth-events?minutes=1440&limit=200${failedOnly ? "&failed_only=true" : ""}`), 10000, [version, failedOnly]);

  const chart = (summary.data?.per_minute || []).map((r) => ({ time: fmtTime(r.minute), Failed: r.failed, Successful: r.ok }));

  return (
    <div className="page">
      <h1>Login Activity</h1>
      <p className="muted">Real login attempts from every agent (SSH, sudo, su, Windows logons) and from this dashboard.</p>
      <ErrorNote error={summary.error || events.error} />
      <Card title="Login attempts per minute (last hour)">
        {chart.length === 0 ? <Empty>No login attempts in the last hour.</Empty> : (
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={chart}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="time" fontSize={11} />
              <YAxis allowDecimals={false} fontSize={11} />
              <Tooltip />
              <Legend />
              <Bar dataKey="Failed" stackId="a" fill="#dc2626" />
              <Bar dataKey="Successful" stackId="a" fill="#16a34a" />
            </BarChart>
          </ResponsiveContainer>
        )}
      </Card>
      <div className="grid-2">
        <Card title="Failed logins by source IP (24 h)">
          {!summary.data?.by_ip?.length ? <Empty>No failed logins.</Empty> : (
            <table className="table">
              <thead><tr><th>IP</th><th>Failed</th><th>Usernames</th><th>Last attempt</th></tr></thead>
              <tbody>{summary.data.by_ip.map((r) => (
                <tr key={r.source_ip}><td>{r.source_ip}</td><td><b>{r.failed}</b></td><td>{r.users}</td><td>{ago(r.last_attempt)}</td></tr>
              ))}</tbody>
            </table>
          )}
        </Card>
        <Card title="Failed logins by username (24 h)">
          {!summary.data?.by_user?.length ? <Empty>No failed logins.</Empty> : (
            <table className="table">
              <thead><tr><th>Username</th><th>Failed</th><th>From IPs</th></tr></thead>
              <tbody>{summary.data.by_user.map((r) => (
                <tr key={r.username}><td>{r.username}</td><td><b>{r.failed}</b></td><td>{r.ips}</td></tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      </div>
      <Card title="Recent login events (24 h)" actions={
        <label className="check small"><input type="checkbox" checked={failedOnly} onChange={(e) => setFailedOnly(e.target.checked)} /> Failed only</label>
      }>
        {!events.data?.length ? <Empty>No login events yet.</Empty> : (
          <table className="table">
            <thead><tr><th>Time</th><th>Host</th><th>Source</th><th>Username</th><th>From IP</th><th>Result</th></tr></thead>
            <tbody>{events.data.map((e) => (
              <tr key={e.id}>
                <td className="nowrap">{fmtDateTime(e.ts)}</td><td>{e.host_id}</td><td>{e.source}</td>
                <td>{e.username}</td><td>{e.source_ip}</td>
                <td>{e.success ? <span className="text-ok">success</span> : <span className="text-high">failed</span>}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
