import React, { useEffect, useMemo, useRef, useState } from "react";
import toast from "react-hot-toast";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ReferenceDot, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import { Empty, ErrorNote, SeverityBadge } from "../components/ui.jsx";
import { ago, usePoll } from "../util.js";

const GRID = "#eef2f7";
const AXIS = "#94a3b8";
const SEVERITIES = ["HIGH", "MEDIUM", "LOW"];
const SEVERITY_COLORS = { HIGH: "#dc2626", MEDIUM: "#d97706", LOW: "#ca8a04" };
const TOOLTIP = {
  contentStyle: { background: "#fff", border: "1px solid #e3e8f0", borderRadius: 8, color: "#0f172a", fontSize: 12 },
  labelStyle: { color: "#64748b" },
};

function useNow(interval = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), interval);
    return () => clearInterval(timer);
  }, [interval]);
  return now;
}

function clock(timestamp) {
  return new Date(timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function shortTime(timestamp) {
  if (!timestamp) return "—";
  return new Date(timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function uptime(bootTime) {
  if (bootTime == null) return "Unavailable";
  const raw = typeof bootTime === "number"
    ? (bootTime > 1e12 ? bootTime : bootTime * 1000)
    : new Date(bootTime).getTime();
  if (!Number.isFinite(raw)) return "Unavailable";
  const seconds = Math.max(0, (Date.now() - raw) / 1000);
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`;
}

function initials(name) {
  return String(name || "?").trim().split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase() || "?";
}

function sessionStarted(value) {
  if (!value) return "Unknown";
  const timestamp = typeof value === "number" ? (value > 1e12 ? value : value * 1000) : new Date(value).getTime();
  return Number.isFinite(timestamp) ? ago(timestamp) : "Unknown";
}

function anomalyMarkers(anomalies, chart) {
  if (!chart.length) return [];
  const markers = [];
  for (const anomaly of anomalies) {
    const timestamp = new Date(anomaly.ts).getTime();
    if (!Number.isFinite(timestamp) || timestamp < chart[0].t - 5000 || timestamp > chart[chart.length - 1].t + 5000) continue;
    let best = chart[0];
    for (const point of chart) {
      if (Math.abs(point.t - timestamp) < Math.abs(best.t - timestamp)) best = point;
    }
    const feature = String(anomaly.top_feature || anomaly.anomaly_type || "").toLowerCase();
    const key = feature.includes("mem") ? "mem" : "cpu";
    markers.push({
      key: `${anomaly.id || timestamp}-${feature}`,
      time: best.time,
      value: best[key],
      label: key,
    });
  }
  return markers.filter((marker) => marker.value != null);
}

function logRateSpark(batches, now) {
  const width = 10000;
  const start = now - 12 * width;
  const buckets = Array.from({ length: 12 }, (_, index) => ({
    time: clock(start + index * width),
    rate: 0,
  }));
  for (const batch of batches) {
    const index = Math.floor((batch.t - start) / width);
    if (index >= 0 && index < buckets.length) buckets[index].rate += batch.count * 6;
  }
  return buckets;
}

function anomalySpark(anomalies, now) {
  const width = 10000;
  const start = now - 12 * width;
  const buckets = Array.from({ length: 12 }, (_, index) => ({
    time: clock(start + index * width),
    count: 0,
  }));
  for (const anomaly of anomalies) {
    const timestamp = new Date(anomaly.ts).getTime();
    const index = Math.floor((timestamp - start) / width);
    if (index >= 0 && index < buckets.length) buckets[index].count += 1;
  }
  return buckets;
}

function Avatar({ name }) {
  return <span className="user-avatar" aria-hidden="true">{initials(name)}</span>;
}

function Sparkline({ points, dataKey, color }) {
  return (
    <div className="kpi-sparkline">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 3, right: 0, bottom: 0, left: 0 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          <Tooltip {...TOOLTIP} formatter={(value) => [`${Number(value).toFixed(1)}`, dataKey]} labelFormatter={(label) => label} />
          <Area
            type="monotone"
            dataKey={dataKey}
            stroke={color}
            strokeWidth={2.5}
            fill={`${color}1c`}
            isAnimationActive={false}
            dot={false}
            connectNulls
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

function KpiTile({ label, value, unit, points, dataKey, color, exceeded, limit, subtitle }) {
  return (
    <article className={`kpi-tile ${exceeded ? "kpi-exceeded" : ""}`} title={limit == null ? undefined : `Limit: ${limit}${unit || ""}`}>
      <span className="kpi-label">{label}</span>
      <div className="kpi-reading">
        <strong>{value == null || !Number.isFinite(Number(value)) ? "—" : Number(value).toLocaleString(undefined, { maximumFractionDigits: 1 })}</strong>
        {unit && <span>{unit}</span>}
      </div>
      {subtitle && <span className="kpi-subtitle">{subtitle}</span>}
      <Sparkline points={points} dataKey={dataKey} color={color} />
    </article>
  );
}

function UserRow({ name, email, online, lastSeen, lastLogin, terminal, host, started }) {
  return (
    <div className="person-row">
      <Avatar name={name} />
      <div className="person-info">
        <div className="person-name">{name || "Unknown"}</div>
        <div className="person-detail">{email || [terminal, host].filter(Boolean).join(" · ") || " "}</div>
      </div>
      <div className="person-meta">
        {online != null
          ? <span className={`badge state-${online ? "online" : "offline"}`}>{online ? "Online" : `Seen ${ago(lastSeen)}`}</span>
          : <span className="person-detail">{started ? `Since ${sessionStarted(started)}` : "Active session"}</span>}
        {lastLogin && <span className="person-detail">Login {shortTime(lastLogin)}</span>}
      </div>
    </div>
  );
}

function SystemUserRow({ user }) {
  return (
    <UserRow
      name={user.name}
      terminal={user.terminal}
      host={user.host}
      started={user.started}
    />
  );
}

export default function Live() {
  const now = useNow();
  const {
    series, latest, seed, active, version, bump, logLines, logBatches, logins, seedLogs, seedLogins, connected,
  } = useLive();
  const [seedError, setSeedError] = useState("");
  const [logFilter, setLogFilter] = useState("ALL");
  const [logSearch, setLogSearch] = useState("");
  const [manualPaused, setManualPaused] = useState(false);
  const [pointerPaused, setPointerPaused] = useState(false);
  const [pausedNewCount, setPausedNewCount] = useState(0);
  const previousBatchId = useRef(0);
  const systemQ = usePoll(() => api("/system"), 15000, [version]);
  const settingsQ = usePoll(() => api("/settings"), 60000);
  const system = systemQ.data;
  const hostId = system?.host_id || null;
  const inventory = system?.inventory || {};

  const settings = useMemo(
    () => Object.fromEntries((settingsQ.data || []).map((item) => [item.name, Number(item.value)])),
    [settingsQ.data],
  );
  const overviewQ = usePoll(
    () => hostId ? api(`/overview?host_id=${encodeURIComponent(hostId)}`) : Promise.resolve(null),
    15000,
    [hostId, version],
  );
  const anomaliesQ = usePoll(
    () => hostId ? api(`/anomalies?host_id=${encodeURIComponent(hostId)}&limit=1000`) : Promise.resolve([]),
    10000,
    [hostId, version],
  );
  const usersQ = usePoll(() => api("/users/online"), 15000);
  const authQ = usePoll(
    () => hostId ? api(`/auth-events?host_id=${encodeURIComponent(hostId)}&limit=10`) : Promise.resolve([]),
    15000,
    [hostId],
  );
  const hostBatches = useMemo(
    () => logBatches.filter((batch) => batch.host_id === hostId),
    [logBatches, hostId],
  );
  const isPaused = manualPaused || pointerPaused;

  useEffect(() => {
    if (!hostId) return undefined;
    let cancelled = false;
    setSeedError("");
    api(`/metrics/${encodeURIComponent(hostId)}?minutes=10`)
      .then((rows) => !cancelled && seed(hostId, rows))
      .catch((error) => !cancelled && setSeedError(error.message));
    api(`/logs?limit=100&host_id=${encodeURIComponent(hostId)}`)
      .then((rows) => !cancelled && seedLogs(hostId, rows))
      .catch((error) => !cancelled && setSeedError(error.message));
    return () => {
      cancelled = true;
    };
  }, [hostId, seed, seedLogs]);

  useEffect(() => {
    if (authQ.data && hostId) seedLogins(authQ.data);
  }, [authQ.data, hostId, seedLogins]);

  useEffect(() => {
    previousBatchId.current = Math.max(0, ...hostBatches.map((batch) => batch.id || 0));
    setPausedNewCount(0);
  }, [hostId]);

  useEffect(() => {
    const fresh = hostBatches.filter((batch) => (batch.id || 0) > previousBatchId.current);
    if (fresh.length) {
      previousBatchId.current = Math.max(...fresh.map((batch) => batch.id || 0));
      if (isPaused) setPausedNewCount((count) => count + fresh.reduce((sum, batch) => sum + batch.count, 0));
      else setPausedNewCount(0);
    }
  }, [hostBatches, isPaused]);

  useEffect(() => {
    if (!isPaused) setPausedNewCount(0);
  }, [isPaused]);

  const points = useMemo(
    () => (series[hostId] || []).filter((point) => point.t >= now - 10 * 60 * 1000),
    [series, hostId, now],
  );
  const sparkPoints = useMemo(
    () => points.filter((point) => point.t >= now - 2 * 60 * 1000).map((point) => ({ ...point, time: clock(point.t) })),
    [points, now],
  );
  const chart = useMemo(() => points.map((point) => ({ ...point, time: clock(point.t) })), [points]);
  const last = latest[hostId] || (series[hostId] || []).at(-1);
  const anomalies = anomaliesQ.data || [];
  const openAlerts = useMemo(
    () => active.filter((alert) => alert.host_id === hostId && alert.status === "open")
      .sort((a, b) => new Date(b.last_seen).getTime() - new Date(a.last_seen).getTime()),
    [active, hostId],
  );
  const alertCounts = useMemo(
    () => Object.fromEntries(SEVERITIES.map((severity) => [severity, openAlerts.filter((alert) => alert.severity === severity).length])),
    [openAlerts],
  );
  const highestSeverity = alertCounts.HIGH ? "HIGH" : alertCounts.MEDIUM || alertCounts.LOW ? "MEDIUM" : null;
  const health = highestSeverity === "HIGH" ? "critical" : highestSeverity ? "warning" : "healthy";
  const metricTimestamp = last?.ts || (points.length ? points[points.length - 1].t : null);
  const isLive = Boolean(connected && system?.online);
  const updatedText = metricTimestamp ? ago(metricTimestamp) : system?.last_seen ? ago(system.last_seen) : "waiting";
  const baselineTarget = Number(system?.baseline_target) || 150;
  const baselineSamples = Number(system?.baseline_samples) || 0;
  const learningPercent = Math.min(100, Math.round((baselineSamples / baselineTarget) * 100));
  const anomaliesToday = Number(overviewQ.data?.anomalies_today) || 0;
  const logSparkPoints = useMemo(() => logRateSpark(hostBatches, now), [hostBatches, now]);
  const anomalySparkPoints = useMemo(() => anomalySpark(anomalies, now), [anomalies, now]);
  const logLinesPerMinute = hostBatches
    .filter((batch) => batch.t >= now - 60000)
    .reduce((sum, batch) => sum + batch.count, 0);
  const currentLogLines = (logLines[hostId] || []).slice(0, 300);
  const logCounts = useMemo(() => currentLogLines.reduce((counts, line) => {
    counts.ALL += 1;
    const level = String(line.level || "INFO").toUpperCase();
    if (level === "ERROR" || level === "CRITICAL") counts.ERRORS += 1;
    if (level === "WARNING") counts.WARNINGS += 1;
    return counts;
  }, { ALL: 0, ERRORS: 0, WARNINGS: 0 }), [currentLogLines]);
  const filteredLogs = useMemo(() => {
    const query = logSearch.trim().toLowerCase();
    return currentLogLines.filter((line) => {
      const level = String(line.level || "INFO").toUpperCase();
      const matchesLevel = logFilter === "ALL"
        || (logFilter === "ERRORS" && (level === "ERROR" || level === "CRITICAL"))
        || (logFilter === "WARNINGS" && level === "WARNING");
      const matchesSearch = !query || [line.source, line.level, line.message]
        .some((value) => String(value || "").toLowerCase().includes(query));
      return matchesLevel && matchesSearch;
    });
  }, [currentLogLines, logFilter, logSearch]);
  const markers = useMemo(() => anomalyMarkers(anomalies, chart), [anomalies, chart]);
  const errorsInLastMinute = Number(last?.error_count) || 0;
  const limitLogRate = Number.isFinite(settings.error_count) ? settings.error_count : null;
  const donutData = SEVERITIES
    .map((severity) => ({ name: severity, value: alertCounts[severity] }))
    .filter((item) => item.value > 0);
  const loggedInUsers = Array.isArray(inventory.logged_in_users) ? inventory.logged_in_users : [];
  const onlineUsers = usersQ.data || [];
  const recentLogins = useMemo(
    () => logins.filter((login) => login.host_id === hostId).slice(0, 10),
    [logins, hostId],
  );
  const processes = last?.top_processes || [];
  const maxProcessCpu = Math.max(1, ...processes.map((process) => Number(process.cpu) || 0));
  const networkChart = chart.slice(-120);

  const resolveAlert = async (id) => {
    try {
      await api(`/alerts/${id}/resolve`, { method: "POST" });
      toast.success("Alert resolved");
      bump();
    } catch (error) {
      toast.error(error.message);
    }
  };

  return (
    <div className="page dashboard-page">
      <header className="dashboard-header">
        <div className="dashboard-title">
          <h1>{system?.hostname || system?.host_id || "Monitored system"}</h1>
          <div className="system-subtitle">
            {[system?.os || inventory.os, inventory.cpu_model, inventory.ram_total_gb != null ? `${inventory.ram_total_gb} GB RAM` : null,
              `Uptime ${uptime(inventory.boot_time)}`].filter(Boolean).join(" · ")}
          </div>
        </div>
        <div className="dashboard-header-status">
          <span className={`live-status ${isLive ? "is-live" : "is-offline"}`}>
            <i />{isLive ? "LIVE" : "OFFLINE"}
          </span>
          <span className="updated-text">{metricTimestamp ? `updated ${updatedText}` : "waiting for metrics"}</span>
          <span className={`health-pill health-${health}`}>
            <i />{health === "critical" ? "CRITICAL" : health === "warning" ? "WARNING" : "HEALTHY"}
          </span>
        </div>
        {!system && <ErrorNote error={systemQ.error} />}
        {system && !system.baseline_ready && (
          <div className="learning-chip">Learning normal behaviour {learningPercent}%</div>
        )}
      </header>

      <ErrorNote error={settingsQ.error || overviewQ.error || anomaliesQ.error || usersQ.error || authQ.error || seedError} />

      <section className="kpi-grid" aria-label="System metrics">
        <KpiTile
          label="CPU"
          value={last?.cpu}
          unit="%"
          points={sparkPoints}
          dataKey="cpu"
          color="#2563eb"
          limit={settings.cpu}
          exceeded={last?.cpu != null && settings.cpu != null && last.cpu > settings.cpu}
        />
        <KpiTile
          label="Memory"
          value={last?.mem}
          unit="%"
          points={sparkPoints}
          dataKey="mem"
          color="#7c3aed"
          limit={settings.mem}
          exceeded={last?.mem != null && settings.mem != null && last.mem > settings.mem}
        />
        <KpiTile
          label="Disk"
          value={last?.disk}
          unit="%"
          points={sparkPoints}
          dataKey="disk"
          color="#0891b2"
          limit={settings.disk}
          exceeded={last?.disk != null && settings.disk != null && last.disk > settings.disk}
        />
        <KpiTile
          label="Log lines / min"
          value={logLinesPerMinute}
          points={logSparkPoints}
          dataKey="rate"
          color="#d97706"
          limit={limitLogRate}
          exceeded={limitLogRate != null && errorsInLastMinute > limitLogRate}
          subtitle={limitLogRate == null ? undefined : `${errorsInLastMinute} error lines · limit ${limitLogRate}/min`}
        />
        <KpiTile
          label="Anomalies today"
          value={overviewQ.data ? anomaliesToday : null}
          points={anomalySparkPoints}
          dataKey="count"
          color="#dc2626"
          exceeded={anomaliesToday > 0}
          subtitle="Detector reports"
        />
      </section>

      <section className="dashboard-activity-row">
        <article className="card activity-chart-card">
          <div className="card-head">
            <div>
              <h2>Real-time system activity</h2>
              <span className="muted tiny">CPU and memory · last 10 minutes</span>
            </div>
            <div className="chart-legend"><span><i className="legend-cpu" />CPU</span><span><i className="legend-memory" />Memory</span></div>
          </div>
          {chart.length < 2 ? <Empty>{hostId ? "Waiting for live readings…" : "Waiting for the monitored system to register."}</Empty> : (
            <ResponsiveContainer width="100%" height={310}>
              <AreaChart data={chart} margin={{ top: 18, right: 12, left: -18, bottom: 0 }}>
                <defs>
                  <linearGradient id="dashboard-cpu-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#2563eb" stopOpacity={0.2} />
                    <stop offset="100%" stopColor="#2563eb" stopOpacity={0.02} />
                  </linearGradient>
                  <linearGradient id="dashboard-mem-fill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#7c3aed" stopOpacity={0.17} />
                    <stop offset="100%" stopColor="#7c3aed" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke={GRID} vertical={false} />
                <XAxis dataKey="time" stroke={AXIS} fontSize={10} tickLine={false} minTickGap={45} />
                <YAxis domain={[0, 100]} unit="%" stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                <Tooltip {...TOOLTIP} formatter={(value, name) => [`${Number(value).toFixed(1)}%`, name]} />
                {settings.cpu != null && <ReferenceLine y={settings.cpu} stroke="#dc2626" strokeDasharray="5 4" />}
                <Area type="monotone" dataKey="cpu" name="CPU" stroke="#2563eb" strokeWidth={2.5} fill="url(#dashboard-cpu-fill)" isAnimationActive={false} dot={false} connectNulls />
                <Area type="monotone" dataKey="mem" name="Memory" stroke="#7c3aed" strokeWidth={2.5} fill="url(#dashboard-mem-fill)" isAnimationActive={false} dot={false} connectNulls />
                {markers.map((marker) => (
                  <ReferenceDot
                    key={marker.key}
                    x={marker.time}
                    y={marker.value}
                    r={5}
                    fill="#dc2626"
                    stroke="#fff"
                    strokeWidth={2}
                    label={{ value: marker.label, position: "top", fill: "#dc2626", fontSize: 10 }}
                  />
                ))}
              </AreaChart>
            </ResponsiveContainer>
          )}
        </article>

        <article className="card anomalies-card">
          <div className="card-head"><h2>Anomalies</h2><span className="muted tiny">{openAlerts.length} open</span></div>
          <div className="anomaly-donut">
            {donutData.length ? (
              <>
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Tooltip {...TOOLTIP} />
                    <Pie data={donutData} dataKey="value" nameKey="name" innerRadius={45} outerRadius={66} paddingAngle={3} isAnimationActive={false}>
                      {donutData.map((item) => <Cell key={item.name} fill={SEVERITY_COLORS[item.name]} />)}
                    </Pie>
                  </PieChart>
                </ResponsiveContainer>
                <div className="anomaly-donut-center"><strong>{openAlerts.length}</strong><span>open</span></div>
              </>
            ) : <div className="donut-empty"><strong>0</strong><span>open</span></div>}
          </div>
          <div className="severity-counts">
            {SEVERITIES.map((severity) => (
              <span key={severity}><i style={{ background: SEVERITY_COLORS[severity] }} />{severity}<b>{alertCounts[severity]}</b></span>
            ))}
          </div>
          <div className="recent-alerts">
            {openAlerts.slice(0, 5).map((alert) => (
              <div className="recent-alert" key={alert.id}>
                <div className="recent-alert-copy">
                  <SeverityBadge severity={alert.severity} />
                  <strong>{alert.anomaly_type}</strong>
                  <span>{ago(alert.last_seen)}</span>
                </div>
                <p>{alert.explanation}</p>
                <button className="btn btn-small btn-primary" onClick={() => resolveAlert(alert.id)}>Resolve</button>
              </div>
            ))}
            {openAlerts.length === 0 && <Empty>No open alerts.</Empty>}
          </div>
        </article>
      </section>

      <section className="card logs-card">
        <div className="card-head logs-card-head">
          <div>
            <h2>Live logs</h2>
            <span className="muted tiny">{logLinesPerMinute.toLocaleString()} lines/min</span>
          </div>
          <div className="logs-tools">
            <div className="log-filter-chips" role="group" aria-label="Filter logs">
              {[
                ["ALL", "All", logCounts.ALL],
                ["ERRORS", "Errors", logCounts.ERRORS],
                ["WARNINGS", "Warnings", logCounts.WARNINGS],
              ].map(([filter, label, count]) => (
                <button key={filter} className={`log-filter-chip ${logFilter === filter ? "active" : ""}`} onClick={() => setLogFilter(filter)}>
                  {label}<span>{count}</span>
                </button>
              ))}
            </div>
            <input type="search" value={logSearch} onChange={(event) => setLogSearch(event.target.value)} placeholder="Search logs…" aria-label="Search logs" />
            <button
              className="btn btn-small"
              onClick={() => {
                setManualPaused((paused) => !paused);
              }}
            >
              {manualPaused ? "Resume" : "Pause"}
            </button>
          </div>
        </div>
        {isPaused && <div className="logs-paused">Paused — {pausedNewCount} new lines</div>}
        <div
          className="logs-table-scroll"
          onMouseEnter={() => !manualPaused && setPointerPaused(true)}
          onMouseLeave={() => setPointerPaused(false)}
        >
          <table className="table logs-table">
            <thead><tr><th>Time</th><th>Source</th><th>Level</th><th>Message</th></tr></thead>
            <tbody>
              {filteredLogs.map((line) => {
                const level = String(line.level || "INFO").toUpperCase();
                const ts = new Date(line.ts).getTime();
                const key = line.id || `${line.ts}-${line.source}-${line.message}`;
                const rowClass = ["ERROR", "CRITICAL"].includes(level) ? "log-row-error" : level === "WARNING" ? "log-row-warning" : "";
                const recent = Number.isFinite(ts) && now - ts < 4000 ? "log-row-new" : "";
                return (
                  <tr className={`${rowClass} ${recent}`} key={key}>
                    <td className="logs-time">{Number.isFinite(ts) ? clock(ts) : "—"}</td>
                    <td className="logs-source">{line.source || "—"}</td>
                    <td><span className={`badge log-level-${level.toLowerCase()}`}>{level}</span></td>
                    <td className="logs-message">{line.message}</td>
                  </tr>
                );
              })}
              {filteredLogs.length === 0 && <tr><td colSpan="4"><Empty>{hostId ? "No real log lines match this filter." : "Waiting for system logs."}</Empty></td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <section className="users-section">
        <div className="dashboard-section-heading"><h2>Who is logged in</h2></div>
        <div className="dashboard-users-grid">
          <article className="card people-card">
            <div className="card-head"><h2>Dashboard users</h2><span className="muted tiny">{onlineUsers.length} users</span></div>
            <div className="people-list">
              {onlineUsers.map((user) => (
                <UserRow
                  key={user.email}
                  name={user.name}
                  email={user.email}
                  online={user.online}
                  lastSeen={user.last_seen}
                  lastLogin={user.last_login}
                />
              ))}
              {!usersQ.data?.length && <Empty>No dashboard users found.</Empty>}
            </div>
          </article>
          <article className="card people-card">
            <div className="card-head"><h2>On this machine</h2><span className="muted tiny">{loggedInUsers.length} sessions</span></div>
            <div className="people-list">
              {loggedInUsers.map((user, index) => <SystemUserRow key={`${user.name}-${user.terminal}-${index}`} user={user} />)}
              {!loggedInUsers.length && <Empty>No interactive users reported.</Empty>}
            </div>
          </article>
        </div>

        <article className="card login-attempt-card">
          <div className="card-head"><h2>Recent login attempts</h2><span className="muted tiny">Live authentication events</span></div>
          <div className="login-table-scroll">
            <table className="table">
              <thead><tr><th>Time</th><th>User</th><th>IP address</th><th>Result</th></tr></thead>
              <tbody>
                {recentLogins.map((login, index) => (
                  <tr key={login.id || `${login.ts}-${login.username}-${index}`}>
                    <td className="nowrap">{shortTime(login.ts)}</td>
                    <td>{login.username || "unknown"}</td>
                    <td>{login.source_ip || "unknown"}</td>
                    <td><span className={`badge login-result ${login.success ? "login-success" : "login-failed"}`}>{login.success ? "Success" : "Failed"}</span></td>
                  </tr>
                ))}
                {!recentLogins.length && <tr><td colSpan="4"><Empty>No recent login attempts.</Empty></td></tr>}
              </tbody>
            </table>
          </div>
        </article>
      </section>

      <section className="dashboard-bottom-grid">
        <article className="card chart-card">
          <div className="card-head">
            <h2>Network (KB/s)</h2>
            <div className="chart-legend"><span><i className="legend-net-in" />In</span><span><i className="legend-net-out" />Out</span></div>
          </div>
          {networkChart.length < 2 ? <Empty>Waiting for network readings…</Empty> : (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={networkChart} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                <CartesianGrid stroke={GRID} vertical={false} />
                <XAxis dataKey="time" stroke={AXIS} fontSize={10} tickLine={false} minTickGap={42} />
                <YAxis stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                <Tooltip {...TOOLTIP} formatter={(value, name) => [`${Number(value).toFixed(1)} KB/s`, name]} />
                <Area type="monotone" dataKey="net_in" name="In" stroke="#2563eb" strokeWidth={2.5} fill="#2563eb1c" isAnimationActive={false} dot={false} connectNulls />
                <Area type="monotone" dataKey="net_out" name="Out" stroke="#16a34a" strokeWidth={2.5} fill="#16a34a1c" isAnimationActive={false} dot={false} connectNulls />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </article>
        <article className="card processes-card">
          <div className="card-head"><h2>Busiest processes</h2><span className="muted tiny">CPU · live</span></div>
          {processes.length ? processes.map((process, index) => {
            const cpu = Number(process.cpu) || 0;
            return (
              <div className="process-row" key={`${process.name}-${index}`}>
                <span className="process-name" title={process.name}>{process.name}</span>
                <div className="process-track"><i style={{ width: `${Math.min(100, (cpu / maxProcessCpu) * 100)}%` }} /></div>
                <strong>{cpu.toFixed(1)}%</strong>
              </div>
            );
          }) : <Empty>Process data will appear with the next metric.</Empty>}
        </article>
      </section>
    </div>
  );
}
