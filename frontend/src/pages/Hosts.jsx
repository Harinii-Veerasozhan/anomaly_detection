import React, { useState } from "react";
import { Link } from "react-router-dom";
import toast from "react-hot-toast";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote } from "../components/ui.jsx";
import { ago, num, usePoll } from "../util.js";

function Meter({ label, value, limit = 90 }) {
  const v = value == null ? 0 : Math.min(100, Number(value));
  const tone = v > limit ? "high" : v > limit - 15 ? "medium" : "ok";
  return (
    <div className="meter">
      <div className="meter-label"><span>{label}</span><span>{value == null ? "-" : `${num(value)}%`}</span></div>
      <div className="meter-track"><div className={`meter-fill meter-${tone}`} style={{ width: `${v}%` }} /></div>
    </div>
  );
}

function KeyBox({ info, onClose }) {
  const server = window.location.origin;
  const cmd = `python agent/agent.py --server ${server} --api-key ${info.api_key}`;
  const copy = (text) => navigator.clipboard?.writeText(text).then(() => toast.success("Copied"));
  return (
    <div className="modal-back">
      <div className="modal">
        <h2>Agent key for {info.host_id}</h2>
        <p className="error-note">Copy it now. It is shown only once.</p>
        <code className="codebox">{info.api_key}</code>
        <button className="btn btn-small" onClick={() => copy(info.api_key)}>Copy key</button>
        <h3>Run the agent on that machine</h3>
        <code className="codebox">{cmd}</code>
        <button className="btn btn-small" onClick={() => copy(cmd)}>Copy command</button>
        <ul className="small muted">
          <li>Inside this Codespace, use <code>--server http://localhost:3000</code> and add <code>--watch-log logs/backend.log</code>.</li>
          <li>From your laptop, first set port 3000 to <b>Public</b> in the Codespaces Ports tab.</li>
          <li>Windows: run PowerShell as Administrator. Linux: use sudo, so login events can be read.</li>
        </ul>
        <button className="btn btn-primary" onClick={onClose}>Done</button>
      </div>
    </div>
  );
}

export default function Hosts() {
  const { isAdmin } = useAuth();
  const { version } = useLive();
  const { data, error, reload } = usePoll(() => api("/hosts"), 5000, [version]);
  const [newId, setNewId] = useState("");
  const [keyInfo, setKeyInfo] = useState(null);

  const add = async (e) => {
    e.preventDefault();
    try {
      setKeyInfo(await api("/hosts", { method: "POST", body: { host_id: newId.trim().toLowerCase() } }));
      setNewId("");
      reload();
    } catch (err) {
      toast.error(err.message);
    }
  };

  const action = async (hostId, what) => {
    if (what === "delete" && !window.confirm(`Delete ${hostId} and all its data?`)) return;
    try {
      if (what === "delete") await api(`/hosts/${hostId}`, { method: "DELETE" });
      if (what === "retrain") toast.success((await api(`/hosts/${hostId}/retrain`, { method: "POST" })).message);
      if (what === "rotate") setKeyInfo(await api(`/hosts/${hostId}/rotate-key`, { method: "POST" }));
      reload();
    } catch (err) {
      toast.error(err.message);
    }
  };

  const hosts = (data || []).filter((h) => h.host_id !== "dashboard");
  const dash = (data || []).find((h) => h.host_id === "dashboard");

  return (
    <div className="page">
      <h1>Machines</h1>
      <ErrorNote error={error} />
      {isAdmin && (
        <Card title="Add a machine to monitor">
          <form className="inline-form" onSubmit={add}>
            <input value={newId} onChange={(e) => setNewId(e.target.value)} placeholder="e.g. codespace or my-laptop"
                   pattern="[a-z0-9][a-z0-9_\-]{2,39}" title="3-40 lowercase letters, digits, - or _" required />
            <button className="btn btn-primary">Add host and get key</button>
          </form>
        </Card>
      )}

      {!data ? <Empty>Loading…</Empty> : hosts.length === 0 ? (
        <Card><Empty>No machines yet. {isAdmin ? "Add one above, then run the agent on it." : "Ask an admin to add one."}</Empty></Card>
      ) : (
        <div className="host-grid">
          {hosts.map((h) => {
            const state = !h.last_seen ? "waiting" : !h.online ? "offline" : h.baseline_ready ? "online" : "learning";
            return (
              <div key={h.host_id} className={`host-card host-${state}`}>
                <div className="host-head">
                  <Link to={`/live/${h.host_id}`} className="host-name">{h.host_id}</Link>
                  <span className={`badge state-${state}`}>{state}</span>
                </div>
                <div className="muted small">{h.hostname || "agent not connected yet"} {h.os ? `· ${h.os}` : ""}</div>
                {state === "learning" && (
                  <div className="small">Learning normal behaviour: {h.baseline_samples} readings so far</div>
                )}
                <Meter label="CPU" value={h.cpu} />
                <Meter label="Memory" value={h.mem} />
                <Meter label="Disk" value={h.disk} />
                <div className="host-foot small">
                  <span>Resp {h.resp_ms == null ? "-" : `${num(h.resp_ms, 0)} ms`}</span>
                  <span>Errors/min {h.error_count ?? "-"}</span>
                  <span>Seen {ago(h.last_seen)}</span>
                </div>
                {h.top_process && <div className="tiny muted">Busiest process: {h.top_process}</div>}
                {h.open_alerts > 0 && <div className="text-high small"><b>{h.open_alerts}</b> open alert(s)</div>}
                {isAdmin && (
                  <div className="host-actions">
                    <button className="btn btn-small" onClick={() => action(h.host_id, "retrain")}>Relearn normal</button>
                    <button className="btn btn-small" onClick={() => action(h.host_id, "rotate")}>New key</button>
                    <button className="btn btn-small btn-danger" onClick={() => action(h.host_id, "delete")}>Delete</button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {dash && (
        <Card title="Dashboard login service">
          <p className="small">
            Every login attempt on this dashboard is a real login event for the host <b>dashboard</b>. Repeated wrong
            passwords are detected like any brute-force attack. Last login attempt: {ago(dash.last_seen)}.
          </p>
        </Card>
      )}
      {keyInfo && <KeyBox info={keyInfo} onClose={() => setKeyInfo(null)} />}
    </div>
  );
}
