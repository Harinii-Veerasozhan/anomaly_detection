import React, { useEffect, useMemo, useState } from "react";
import toast from "react-hot-toast";
import {
  Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { API_BASE, api, getToken } from "../api.js";
import { usePoll } from "../util.js";
import "./Reports.css";

const TABS = [
  ["users", "Users"],
  ["logins", "Logins"],
  ["logs", "Logs"],
  ["alerts", "Alerts"],
];
const PAGE_SIZE = 50;
const COLUMNS = {
  users: [["name", "Name"], ["email", "Email"], ["online", "Status"], ["last_login", "Last login"], ["login_count", "Logins"]],
  logins: [["time", "Time"], ["username", "User"], ["source_ip", "IP"], ["success", "Result"], ["source", "Source"], ["host_id", "Machine"]],
  logs: [["time", "Time"], ["host_id", "Machine"], ["source", "Source"], ["level", "Level"], ["message", "Message"], ["repeat_count", "Count"]],
  alerts: [["time", "Time"], ["host_id", "Machine"], ["problem", "Problem"], ["severity", "Severity"], ["status", "Status"], ["explanation", "Explanation"]],
};

function rangeFor(preset) {
  const to = new Date();
  const from = new Date(to);
  if (preset === "today") from.setHours(0, 0, 0, 0);
  else if (preset === "7d") from.setDate(from.getDate() - 7);
  else from.setDate(from.getDate() - 30);
  return { from, to };
}

function dateLabel(value) {
  if (!value) return "—";
  return new Date(value).toLocaleDateString([], { month: "short", day: "numeric" });
}

function count(value) {
  return Number(value || 0).toLocaleString();
}

function displayCell(row, key) {
  const value = row[key];
  if (value == null || value === "") return "—";
  if (["time", "last_login"].includes(key)) return new Date(value).toLocaleString([], { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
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
  return "";
}

function Stat({ label, value }) {
  return <article className="report-stat"><div className="report-stat-label">{label}</div><div className="report-stat-value">{value}</div></article>;
}

export default function Data() {
  const [preset, setPreset] = useState("7d");
  const [range, setRange] = useState(() => rangeFor("7d"));
  const [active, setActive] = useState("alerts");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(1);
  const [showAll, setShowAll] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearch(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  const rangeQuery = useMemo(() => new URLSearchParams({
    from: range.from.toISOString(), to: range.to.toISOString(),
  }).toString(), [range]);

  useEffect(() => setPage(1), [active, rangeQuery, debouncedSearch, showAll]);

  const summary = usePoll(() => api(`/reports/summary?${rangeQuery}`), 30000, [rangeQuery]);
  const charts = usePoll(() => api(`/reports/charts?${rangeQuery}`), 30000, [rangeQuery]);
  const tableData = usePoll(() => {
    const params = new URLSearchParams(rangeQuery);
    params.set("page", String(page));
    params.set("page_size", String(PAGE_SIZE));
    if (debouncedSearch) params.set("q", debouncedSearch);
    if (active === "logs") params.set("include_info", String(showAll));
    return api(`/reports/${active}?${params.toString()}`);
  }, 30000, [active, rangeQuery, debouncedSearch, page, showAll]);

  const chooseRange = (value) => {
    setPreset(value);
    setRange(rangeFor(value));
  };

  const downloadCsv = async () => {
    setDownloading(true);
    try {
      const params = new URLSearchParams(rangeQuery);
      if (debouncedSearch) params.set("q", debouncedSearch);
      if (active === "logs") params.set("include_info", String(showAll));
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
  const rows = tableData.data?.rows || [];
  const total = tableData.data?.total || 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const columns = COLUMNS[active];
  const chartData = charts.data?.activity || [];
  const stats = [
    ["Logins", count(Number(s.logins?.success || 0) + Number(s.logins?.failed || 0))],
    ["Log errors", count(s.logs?.errors)],
    ["Alerts", count(s.alerts?.total)],
    ["Anomalies", count(s.anomalies?.total)],
  ];

  return (
    <div className="reports-page">
      <header className="reports-header">
        <h1>Reports</h1>
        <div className="report-range" role="group" aria-label="Date range">
          {[["today", "Today"], ["7d", "7 days"], ["30d", "30 days"]].map(([value, label]) => (
            <button type="button" key={value} className={`report-range-chip ${preset === value ? "active" : ""}`}
              aria-pressed={preset === value} onClick={() => chooseRange(value)}>{label}</button>
          ))}
        </div>
      </header>

      {summary.error && <div className="report-error" role="alert">{summary.error}</div>}
      <section className="report-stats" aria-label="Summary">
        {stats.map(([label, value]) => <Stat key={label} label={label} value={value} />)}
      </section>

      {charts.error && <div className="report-error" role="alert">{charts.error}</div>}
      <section className="report-charts" aria-label="Alerts and anomalies per day">
        <div className="report-card report-chart-card">
          <h2>Alerts and anomalies per day</h2>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={chartData} margin={{ top: 8, right: 12, bottom: 4, left: -12 }}>
              <CartesianGrid stroke="#edf1f7" />
              <XAxis dataKey="time" tickFormatter={dateLabel} minTickGap={25} />
              <YAxis allowDecimals={false} />
              <Tooltip labelFormatter={dateLabel} />
              <Legend />
              <Bar dataKey="alerts" name="Alerts" fill="#dc2626" radius={[4, 4, 0, 0]} />
              <Bar dataKey="anomalies" name="Anomalies" fill="#2563eb" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="report-card report-table-card">
        <div className="report-tabs" role="tablist" aria-label="Report tables">
          {TABS.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={active === id}
              className={active === id ? "active" : ""} onClick={() => setActive(id)}>{label}</button>
          ))}
        </div>
        <div className="report-table-tools">
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
            placeholder={`Search ${active}…`} aria-label={`Search ${active}`} />
          {active === "logs" && (
            <label className="report-show-info">
              <input type="checkbox" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />
              Show all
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
                <tr key={row.id || `${row.host_id || ""}-${row.time || row.last_login || ""}-${index}`}>
                  {columns.map(([key, label]) => {
                    const className = cellClass(key, row);
                    return (
                      <td key={key} data-label={label} className={["message", "explanation"].includes(key) ? "report-long-text" : ""}>
                        {className ? <span className={className}>{displayCell(row, key)}</span> : displayCell(row, key)}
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
