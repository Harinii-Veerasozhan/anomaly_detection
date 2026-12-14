import React from "react";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote } from "../components/ui.jsx";
import { ago, usePoll } from "../util.js";

export default function Warnings() {
  const { version } = useLive();
  const { data, error } = usePoll(() => api("/alerts?status=active&predicted=true"), 15000, [version]);

  return (
    <div className="page">
      <h1>Early Warnings</h1>
      <p className="muted">
        The detector fits a trend line to the last 10 minutes of CPU, memory, disk and error rate on every machine. If the
        trend will cross its limit within the forecast horizon (Settings), a LOW warning appears here before anything breaks.
        Only steady trends can be forecast; sudden spikes are caught by the rules and the ML model.
      </p>
      <ErrorNote error={error} />
      {!data ? <Empty>Loading…</Empty> : data.length === 0 ? (
        <Card><Empty>No problems predicted right now.</Empty></Card>
      ) : (
        <div className="warn-list">
          {data.map((a) => (
            <div key={a.id} className="warn-card">
              <div className="warn-head"><b>{a.host_id}</b> · {a.anomaly_type} <span className="muted">· {ago(a.last_seen)}</span></div>
              <div>{a.explanation}</div>
              <div className="tiny muted">Re-checked {a.repeat_count} time(s) since {new Date(a.first_seen).toLocaleTimeString()}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
