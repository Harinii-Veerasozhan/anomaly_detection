import React, { useState } from "react";
import toast from "react-hot-toast";
import { api, getToken } from "../api.js";
import { useLive } from "../live.jsx";
import { Card, Empty, ErrorNote, SeverityBadge, StatusBadge } from "../components/ui.jsx";
import { fmtDateTime, usePoll } from "../util.js";

const TABS = [
  ["users", "Users"],
  ["logins", "Logins"],
  ["alerts", "Alerts"],
  ["readings", "Readings"],
  ["logs", "Logs"],
  ["actions", "Actions"],
];

const LABELS = {
  name: "Name",
  email: "Email",
  online: "Status",
  last_login: "Last login",
  last_seen: "Last seen",
  created_at: "Created",
  time: "Time",
  who: "User",
  from_ip: "IP address",
  result: "Result",
  machine: "Machine",
  source: "Source",
  problem: "Problem",
  severity: "Severity",
  status: "Status",
  repeats: "Repeats",
  explanation: "Explanation",
  cpu: "CPU",
  mem: "Memory",
  disk: "Disk",
  resp_ms: "Response",
  error_count: "Errors",
  net_in: "Network in",
  net_out: "Network out",
  level: "Level",
  message: "Message",
  hostname: "Hostname",
  os: "OS",
  cpu_model: "CPU model",
  ram_total_gb: "RAM",
  action: "Action",
  target: "Target",
};

function cellValue(column, value) {
  if (value == null || value === "") return "-";
  if (["time", "last_login", "last_seen", "created_at"].includes(column)) return fmtDateTime(value);
  if (["cpu", "mem", "disk"].includes(column)) return `${Number(value).toFixed(1)}%`;
  if (column === "resp_ms") return `${Number(value).toFixed(1)} ms`;
  if (column === "net_in" || column === "net_out") return `${Number(value).toFixed(1)} KB/s`;
  if (column === "ram_total_gb") return `${Number(value).toFixed(2)} GB`;
  return String(value);
}

function DataCell({ column, value }) {
  if (column === "online") {
    return <span className={`badge state-${value ? "online" : "offline"}`}>{value ? "Online" : "Offline"}</span>;
  }
  if (column === "severity") return <SeverityBadge severity={value} />;
  if (column === "status") return <StatusBadge status={value} />;
  if (column === "level" && value) {
    return <span className={`badge log-level-${String(value).toLowerCase()}`}>{value}</span>;
  }
  if (column === "result" && value) {
    return <span className={`badge data-result data-result-${String(value).toLowerCase()}`}>{value}</span>;
  }
  return cellValue(column, value);
}

export default function Data() {
  const { version } = useLive();
  const [active, setActive] = useState("users");
  const [search, setSearch] = useState("");
  const [downloading, setDownloading] = useState(false);
  const system = usePoll(() => api("/system"), 60000);
  const hostId = system.data?.host_id;
  const counts = usePoll(
    () => hostId ? api(`/data/counts?host_id=${encodeURIComponent(hostId)}`) : Promise.resolve(null),
    5000,
    [version, hostId],
  );
  const data = usePoll(() => {
    if (active !== "users" && !hostId) return Promise.resolve({ rows: [], total: 0 });
    const params = new URLSearchParams({ limit: "200" });
    if (search.trim()) params.set("q", search.trim());
    if (active !== "users" && hostId) params.set("host_id", hostId);
    return api(`/data/${active}?${params.toString()}`);
  }, 5000, [active, search, version, hostId]);
  const displayedColumns = data.data?.rows?.[0] ? Object.keys(data.data.rows[0]) : null;
  const viewColumns = displayedColumns || {
    users: ["name", "email", "online", "last_login", "last_seen", "created_at"],
    logins: ["time", "who", "from_ip", "result", "machine", "source"],
    alerts: ["time", "machine", "problem", "severity", "status", "repeats", "explanation"],
    readings: ["time", "machine", "cpu", "mem", "disk", "resp_ms", "error_count", "net_in", "net_out"],
    logs: ["time", "machine", "source", "level", "message"],
    actions: ["time", "machine", "action", "target"],
  }[active];

  const downloadCsv = async () => {
    if (active !== "users" && !hostId) return;
    setDownloading(true);
    try {
      const params = new URLSearchParams({ limit: "1000" });
      if (search.trim()) params.set("q", search.trim());
      if (active !== "users" && hostId) params.set("host_id", hostId);
      const response = await fetch(`/api/data/${active}.csv?${params.toString()}`, {
        headers: { Authorization: `Bearer ${getToken() || ""}` },
      });
      if (!response.ok) {
        let detail = `Request failed (${response.status})`;
        const text = await response.text();
        try {
          detail = JSON.parse(text).detail || text || detail;
        } catch {
          detail = text || detail;
        }
        throw new Error(detail);
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `${active}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      toast.error(error.message);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="page">
      <div className="toolbar">
        <h1>Reports</h1>
        <button className="btn btn-primary" onClick={downloadCsv} disabled={downloading || (active !== "users" && !hostId)}>
          {downloading ? "Preparing…" : "Download CSV"}
        </button>
      </div>
      <div className="data-tabs" role="tablist" aria-label="Data views">
        {TABS.map(([id, label]) => (
          <button
            key={id}
            className={`tab ${active === id ? "active" : ""}`}
            onClick={() => setActive(id)}
            role="tab"
            aria-selected={active === id}
          >
            {label}<span className="data-tab-count">{counts.data?.[id] ?? "…"}</span>
          </button>
        ))}
      </div>
      <div className="toolbar data-toolbar">
        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder={`Search ${active}…`}
          aria-label={`Search ${active}`}
        />
        <span className="muted small">
          {data.data ? `${data.data.total} matching records · showing ${data.data.rows.length}` : "Loading…"}
        </span>
      </div>
      <ErrorNote error={counts.error || data.error} />
      {system.error && <ErrorNote error={system.error} />}
      <Card className="data-card">
        {!data.data ? <Empty>Loading…</Empty> : data.data.rows.length === 0 ? <Empty>No matching records.</Empty> : (
          <table className="table">
            <thead>
              <tr>{viewColumns.map((column) => <th key={column}>{LABELS[column] || column}</th>)}</tr>
            </thead>
            <tbody>
              {data.data.rows.map((row, index) => (
                <tr key={`${row.id ?? row.time ?? row.email ?? row.machine}-${index}`}>
                  {viewColumns.map((column) => (
                    <td
                      key={column}
                      className={["time", "last_login", "last_seen", "created_at"].includes(column) ? "nowrap" :
                        ["explanation", "message"].includes(column) ? "explain" : ""}
                    >
                      <DataCell column={column} value={row[column]} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
