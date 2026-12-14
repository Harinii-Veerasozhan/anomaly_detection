import React from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import { Card, Empty } from "../components/ui.jsx";
import { fmtDateTime, usePoll } from "../util.js";

export default function Remediation() {
  const { isAdmin } = useAuth();
  const { version } = useLive();
  const actions = usePoll(() => api("/remediation"), 15000, [version]);
  const blocked = usePoll(() => api("/blocked"), 15000, [version]);
  const sms = usePoll(() => (isAdmin ? api("/notifications") : Promise.resolve([])), 15000, [version]);

  return (
    <div className="page">
      <h1>Remediation</h1>
      <p className="muted">
        HIGH alerts trigger an automatic response. In this project the response is <b>simulated</b>: it is recorded here
        and never touches the real machine.
      </p>
      <Card title="Remediation actions">
        {!actions.data?.length ? <Empty>No actions yet. They appear when a HIGH alert happens.</Empty> : (
          <table className="table">
            <thead><tr><th>Time</th><th>Host</th><th>Action</th><th>Target</th><th>Alert</th></tr></thead>
            <tbody>{actions.data.map((r) => (
              <tr key={r.id}><td className="nowrap">{fmtDateTime(r.ts)}</td><td>{r.host_id}</td><td>{r.action}</td><td>{r.target || "-"}</td><td>#{r.alert_id}</td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title="Blocked IPs and users (simulated)">
        {!blocked.data?.length ? <Empty>Nothing blocked.</Empty> : (
          <table className="table">
            <thead><tr><th>Time</th><th>Host</th><th>Type</th><th>Value</th><th>Alert</th></tr></thead>
            <tbody>{blocked.data.map((r) => (
              <tr key={r.id}><td className="nowrap">{fmtDateTime(r.ts)}</td><td>{r.host_id}</td><td>{r.entity_type}</td><td><b>{r.value}</b></td><td>#{r.alert_id}</td></tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {isAdmin && (
        <Card title="SMS log">
          {!sms.data?.length ? <Empty>No SMS yet. One is sent for every HIGH alert to admins with SMS switched on.</Empty> : (
            <table className="table">
              <thead><tr><th>Time</th><th>To</th><th>Mode</th><th>Message</th><th>Result</th></tr></thead>
              <tbody>{sms.data.map((n) => (
                <tr key={n.id}>
                  <td className="nowrap">{fmtDateTime(n.sent_at)}</td>
                  <td>{n.user_name || "-"}<div className="tiny muted">{n.phone || ""}</div></td>
                  <td>{n.mode === "simulated" ? "simulated SMS" : n.mode}</td>
                  <td className="explain">{n.message}</td>
                  <td>{n.success ? <span className="text-ok">sent</span> : <span className="text-high" title={n.error}>failed: {n.error}</span>}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  );
}
