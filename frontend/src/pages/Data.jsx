import React, { useEffect, useMemo, useState } from "react";
import toast from "react-hot-toast";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import { API_BASE, api, getToken } from "../api.js";
import { usePoll } from "../util.js";
import "./Reports.css";

const TABS = [
  ["alerts", "Alerts"],
  ["logs", "Logs"],
  ["readings", "Readings"],
  ["logins", "Logins"],
  ["users", "Users"],
  ["actions", "Actions"],
];
const PAGE_SIZE = 50;

const COLUMNS = {
  alerts: [["time", "Time"], ["problem", "Problem"], ["severity", "Severity"], ["status", "Status"],
    ["explanation", "Explanation"], ["resolved_by", "Resolved by"]],
  logs: [["time", "Time"], ["host_id", "Machine"], ["source", "Source"], ["level", "Level"],
    ["message", "Message"], ["repeat_count", "Count"]],
  readings: [["time", "Minute"], ["host_id", "Machine"], ["cpu_avg", "CPU avg"], ["cpu_max", "CPU peak"],
    ["mem_avg", "Memory avg"], ["mem_max", "Memory peak"], ["disk_avg", "Disk avg"],
    ["disk_max", "Disk peak"], ["net_in_avg", "Net in avg"], ["net_in_max", "Net in peak"],
    ["net_out_avg", "Net out avg"], ["net_out_max", "Net out peak"], ["resp_ms_avg", "Response avg"],
    ["resp_ms_max", "Response peak"], ["error_count_max", "Errors"]],
  logins: [["time", "Time"], ["username", "User"], ["source_ip", "IP"], ["success", "Result"],
    ["source", "Where"], ["host_id", "Machine"]],
  users: [["name", "Name"], ["email", "Email"], ["online", "Status"], ["last_login", "Last login"],
    ["login_count", "Logins"]],
  actions: [["time", "Time"], ["machine", "Machine"], ["action", "Action"], ["target", "Target"], ["result", "Result"]],
};

function rangeFor(preset) {
  const to = new Date();
  const from = new Date(to);
  if (preset === "today") from.setHours(0, 0, 0, 0);
  else if (preset === "7d") from.setDate(from.getDate() - 7);
  else if (preset === "30d") from.setDate(from.getDate() - 30);
  return { from, to };
}

function localInput(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function dateLabel(value, detailed = false) {
  if (!value) return "—";
  const date = new Date(value);
  return detailed
    ? date.toLocaleString([], { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function count(value) {
  return Number(value || 0).toLocaleString();
}

function displayCell(row, key) {
  const value = row[key];
  if (value == null || value === "") return "—";
  if (["time", "last_login"].includes(key)) return dateLabel(value, true);
  if (["cpu_avg", "cpu_max", "mem_avg", "mem_max", "disk_avg", "disk_max"].includes(key)) return `${Number(value).toFixed(1)}%`;
  if (["net_in_avg", "net_in_max", "net_out_avg", "net_out_max"].includes(key)) return `${Number(value).toFixed(1)} KB/s`;
  if (key === "resp_ms_avg" || key === "resp_ms_max") return `${Number(value).toFixed(1)} ms`;
  if (key === "repeat_count") return Number(value) > 1 ? `×${count(value)}` : "1";
  if (key === "success") return value ? "Success" : "Failed";
  if (key === "online") return value ? "Online" : "Offline";
  return String(value);
}

function cellClass(key, row) {
  if (key === "severity") return `badge sev-${String(row[key]).toLowerCase()}`;
  if (key === "status") return `badge status-${String(row[key]).toLowerCase()}`;
  if (key === "success") return `badge ${row[key] ? "status-resolved" : "sev-high"}`;
  if (key === "online") return `badge ${row[key] ? "status-resolved" : "status-acknowledged"}`;
  if (key === "level") return `badge log-level-${String(row[key]).toLowerCase()}`;
  if (key === "repeat_count" && Number(row[key]) > 1) return "badge report-repeat";
  return "";
}

function Stat({ label, value, detail }) {
  return (
    <article className="report-stat">
      <div className="report-stat-label">{label}</div>
      <div className="report-stat-value">{value}</div>
      {detail && <div className="report-stat-detail">{detail}</div>}
    </article>
  );
}

function ChartCard({ title, children }) {
  return (
    <section className="report-card report-chart-card">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export default function Data() {
  const [preset, setPreset] = useState("7d");
  const [range, setRange] = useState(() => rangeFor("7d"));
  const [active, setActive] = useState("alerts");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [showInfo, setShowInfo] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const rangeQuery = useMemo(() => {
    const params = new URLSearchParams({ from: range.from.toISOString(), to: range.to.toISOString() });
    return params.toString();
  }, [range]);

  useEffect(() => setPage(1), [active, rangeQuery, debouncedSearch, showInfo]);

  const summary = usePoll(() => api(`/reports/summary?${rangeQuery}`), 30000, [rangeQuery]);
  const charts = usePoll(() => api(`/reports/charts?${rangeQuery}`), 30000, [rangeQuery]);
  const tableData = usePoll(() => {
    const params = new URLSearchParams(rangeQuery);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    if (debouncedSearch) params.set("q", debouncedSearch);
    if (active === "logs") params.set("include_info", String(showInfo));
    return api(`/reports/${active}?${params.toString()}`);
  }, 30000, [active, rangeQuery, debouncedSearch, page, showInfo]);

  const changePreset = (value) => {
    setPreset(value);
    if (value !== "custom") setRange(rangeFor(value));
  };

  const updateCustomDate = (key, value) => {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return;
    setRange((current) => ({ ...current, [key]: date }));
  };

  const downloadCsv = async () => {
    setDownloading(true);
    try {
      const params = new URLSearchParams(rangeQuery);
      if (debouncedSearch) params.set("q", debouncedSearch);
      if (active === "logs") params.set("include_info", String(showInfo));
      const response = await fetch(`${API_BASE}/api/reports/${active}.csv?${params.toString()}`, {
        headers: { Authorization: `Bearer ${getToken() || ""}` },
      });
      if (!response.ok) {
        const text = await response.text();
        let detail = `Request failed (${response.status})`;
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
      link.download = `reports-${active}.csv`;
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

  const s = summary.data || {};
  const anomalies = s.anomalies || {};
  const alerts = s.alerts || {};
  const resources = s.resources || {};
  const logs = s.logs || {};
  const logins = s.logins || {};
  const users = s.users || {};
  const statCards = [
    { label: "Anomalies", value: count(anomalies.total), detail: `High ${count(anomalies.high)} · Medium ${count(anomalies.medium)} · Low ${count(anomalies.low)}` },
    { label: "Alerts", value: `${count(alerts.resolved)} resolved`, detail: `${count(alerts.open)} open` },
    { label: "CPU", value: resources.cpu_avg == null ? "—" : `${Number(resources.cpu_avg).toFixed(1)}% avg`, detail: `${resources.cpu_peak == null ? "—" : `${Number(resources.cpu_peak).toFixed(1)}%`} peak` },
    { label: "Memory", value: resources.mem_avg == null ? "—" : `${Number(resources.mem_avg).toFixed(1)}% avg`, detail: `${resources.mem_peak == null ? "—" : `${Number(resources.mem_peak).toFixed(1)}%`} peak` },
    { label: "Log lines", value: count(Number(logs.errors || 0) + Number(logs.warnings || 0) + Number(logs.info || 0)), detail: `Errors ${count(logs.errors)} · Warnings ${count(logs.warnings)} · Info ${count(logs.info)}` },
    { label: "Logins", value: count(Number(logins.success || 0) + Number(logins.failed || 0)), detail: `Success ${count(logins.success)} · Failed ${count(logins.failed)}` },
    { label: "Users", value: count(users.total), detail: `${count(users.online)} online now` },
  ];

  const rows = tableData.data?.rows || [];
  const total = tableData.data?.total || 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const columns = COLUMNS[active];
  const chartData = charts.data || {};
  const hourlyTick = (value) => dateLabel(value);
  const dailyTick = (value) => new Date(value).toLocaleDateString([], { month: "short", day: "numeric" });

  return (
    <div className="reports-page">
      <header className="reports-header">
        <div>
          <h1>Reports</h1>
          <p>Explore stored system activity over a selected time range.</p>
        </div>
        <div className="report-range">
          <label htmlFor="report-range">Date range</label>
          <select id="report-range" value={preset} onChange={(event) => changePreset(event.target.value)}>
            <option value="today">Today</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="custom">Custom</option>
          </select>
          {preset === "custom" && (
            <div className="report-custom-range">
              <input aria-label="From date" type="datetime-local" value={localInput(range.from)}
                onChange={(event) => updateCustomDate("from", event.target.value)} />
              <span>to</span>
              <input aria-label="To date" type="datetime-local" value={localInput(range.to)}
                onChange={(event) => updateCustomDate("to", event.target.value)} />
            </div>
          )}
        </div>
      </header>

      {summary.error && <div className="report-error" role="alert">{summary.error}</div>}
      <section className="report-stats" aria-label="Summary">
        {statCards.map((card) => <Stat key={card.label} {...card} />)}
      </section>

      {charts.error && <div className="report-error" role="alert">{charts.error}</div>}
      <section className="report-charts" aria-label="Charts">
        <ChartCard title="CPU and memory per hour">
          <ResponsiveContainer width="100%" height={260}>
            <LineChart data={chartData.resources || []} margin={{ top: 8, right: 12, bottom: 4, left: -12 }}>
              <CartesianGrid stroke="#edf1f7" />
              <XAxis dataKey="time" tickFormatter={hourlyTick} minTickGap={30} />
              <YAxis unit="%" />
              <Tooltip labelFormatter={(value) => dateLabel(value, true)} />
              <Legend />
              <Line type="monotone" dataKey="cpu_avg" name="CPU" stroke="#2563eb" dot={false} strokeWidth={2} />
              <Line type="monotone" dataKey="mem_avg" name="Memory" stroke="#7c3aed" dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Anomalies per day">
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={chartData.anomalies || []} margin={{ top: 8, right: 12, bottom: 4, left: -12 }}>
              <CartesianGrid stroke="#edf1f7" />
              <XAxis dataKey="time" tickFormatter={dailyTick} minTickGap={25} />
              <YAxis allowDecimals={false} />
              <Tooltip labelFormatter={(value) => dailyTick(value)} />
              <Legend />
              <Bar dataKey="high" name="High" stackId="severity" fill="#dc2626" />
              <Bar dataKey="medium" name="Medium" stackId="severity" fill="#d97706" />
              <Bar dataKey="low" name="Low" stackId="severity" fill="#ca8a04" />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Log errors and warnings per hour">
          <ResponsiveContainer width="100%" height={260}>
            <LineChart data={chartData.logs || []} margin={{ top: 8, right: 12, bottom: 4, left: -12 }}>
              <CartesianGrid stroke="#edf1f7" />
              <XAxis dataKey="time" tickFormatter={hourlyTick} minTickGap={30} />
              <YAxis allowDecimals={false} />
              <Tooltip labelFormatter={(value) => dateLabel(value, true)} />
              <Legend />
              <Line type="monotone" dataKey="errors" name="Errors" stroke="#dc2626" dot={false} strokeWidth={2} />
              <Line type="monotone" dataKey="warnings" name="Warnings" stroke="#d97706" dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Logins per day">
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={chartData.logins || []} margin={{ top: 8, right: 12, bottom: 4, left: -12 }}>
              <CartesianGrid stroke="#edf1f7" />
              <XAxis dataKey="time" tickFormatter={dailyTick} minTickGap={25} />
              <YAxis allowDecimals={false} />
              <Tooltip labelFormatter={(value) => dailyTick(value)} />
              <Legend />
              <Bar dataKey="success" name="Success" stackId="login" fill="#16a34a" />
              <Bar dataKey="failed" name="Failed" stackId="login" fill="#dc2626" />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </section>

      <section className="report-card report-table-card">
        <div className="report-tabs" role="tablist" aria-label="Report tables">
          {TABS.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={active === id}
              className={active === id ? "active" : ""} onClick={() => setActive(id)}>
              {label}
            </button>
          ))}
        </div>
        <div className="report-table-tools">
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
            placeholder={`Search ${active}…`} aria-label={`Search ${active}`} />
          {active === "logs" && (
            <label className="report-show-info">
              <input type="checkbox" checked={showInfo} onChange={(event) => setShowInfo(event.target.checked)} />
              Show info
            </label>
          )}
          <span className="report-total">{count(total)} records</span>
          <button type="button" className="btn btn-primary" onClick={downloadCsv} disabled={downloading}>
            {downloading ? "Preparing…" : "Download CSV"}
          </button>
        </div>
        {tableData.error && <div className="report-error" role="alert">{tableData.error}</div>}
        <div className="report-table-scroll">
          <table className="table report-table">
            <thead><tr>{columns.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead>
            <tbody>
              {tableData.data && rows.length === 0 && (
                <tr><td className="report-empty" colSpan={columns.length}>No records in this range.</td></tr>
              )}
              {rows.map((row, index) => (
                <tr key={row.id || `${row.host_id || row.machine || ""}-${row.time || row.last_login || ""}-${index}`}>
                  {columns.map(([key]) => {
                    const className = cellClass(key, row);
                    return (
                      <td key={key} className={["message", "explanation"].includes(key) ? "report-long-text" : ""}>
                        {className
                          ? <span className={className}>{displayCell(row, key)}</span>
                          : displayCell(row, key)}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {!tableData.data && !tableData.error && (
                <tr><td className="report-empty" colSpan={columns.length}>Loading records…</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <footer className="report-pagination">
          <span>Page {page} of {pages}</span>
          <div>
            <button type="button" className="btn" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Previous</button>
            <button type="button" className="btn" disabled={page >= pages} onClick={() => setPage((value) => value + 1)}>Next</button>
          </div>
        </footer>
      </section>
    </div>
  );
}
