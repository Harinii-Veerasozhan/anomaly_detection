import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import toast from "react-hot-toast";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ReferenceDot, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "../api.js";
import { useLive } from "../live.jsx";
import Gauge from "../components/Gauge.jsx";
import MonitorDevice from "../components/MonitorDevice.jsx";
import { Card, Empty, ErrorNote, SeverityBadge } from "../components/ui.jsx";
import { scoreSeries } from "../score.js";
import { ago, usePoll } from "../util.js";

const OFFLINE_MS = 30000;
const SCORE_MIN = 0;
const SCORE_MAX = 10;
const SCORE_THRESHOLD = 3;
const SCORE_THRESHOLD_OFFSET = `${((SCORE_MAX - SCORE_THRESHOLD) / (SCORE_MAX - SCORE_MIN)) * 100}%`;
const SERIES = [
  { key: "cpu", name: "CPU", color: "#2563eb" },
  { key: "mem", name: "Memory", color: "#7c3aed" },
  { key: "disk", name: "Disk", color: "#0891b2" },
];
const SEV_COLOR = { HIGH: "#dc2626", MEDIUM: "#d97706", LOW: "#ca8a04" };
const TYPE_COLORS = ["#2563eb", "#7c3aed", "#0891b2", "#d97706", "#dc2626", "#16a34a", "#ca8a04", "#64748b"];
const GRID = "#eef2f7";
const AXIS = "#94a3b8";
const TOOLTIP = {
  contentStyle: { background: "#ffffff", border: "1px solid #e3e8f0", borderRadius: 8, color: "#0f172a", fontSize: 12 },
  labelStyle: { color: "#64748b" },
};

function anomalyMarkers(anomalies, chart, valueKey = null) {
  if (!chart.length) return [];
  const first = chart[0].t;
  const out = new Map();
  for (const anomaly of anomalies) {
    const ts = new Date(anomaly.ts).getTime();
    if (!Number.isFinite(ts) || ts < first - 5000) continue;
    let best = chart[chart.length - 1];
    let lo = 0;
    let hi = chart.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (chart[mid].t < ts) lo = mid + 1;
      else hi = mid - 1;
    }
    for (const index of [lo - 1, lo]) {
      if (chart[index] && Math.abs(chart[index].t - ts) < Math.abs(best.t - ts)) best = chart[index];
    }
    const feature = anomaly.top_feature || anomaly.anomaly_type;
    const key = valueKey || (["cpu", "mem", "disk"].includes(feature) ? feature : "cpu");
    const previous = out.get(best.time);
    if (!previous || (anomaly.severity === "HIGH" && previous.severity !== "HIGH")) {
      out.set(best.time, {
        time: best.time,
        y: best[key] ?? best.cpu ?? 0,
        severity: anomaly.severity,
        label: anomaly.anomaly_type,
      });
    }
  }
  return [...out.values()];
}

function perMinute(anomalies, now) {
  const buckets = new Map();
  for (let i = 29; i >= 0; i -= 1) {
    const minute = Math.floor((now - i * 60000) / 60000) * 60000;
    buckets.set(minute, {
      time: new Date(minute).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      HIGH: 0,
      MEDIUM: 0,
      LOW: 0,
    });
  }
  for (const anomaly of anomalies) {
    const minute = Math.floor(new Date(anomaly.ts).getTime() / 60000) * 60000;
    const bucket = buckets.get(minute);
    if (bucket && Object.hasOwn(bucket, anomaly.severity)) bucket[anomaly.severity] += 1;
  }
  return [...buckets.values()];
}

function logRateSeries(batches, now) {
  const bucketMs = 5000;
  const end = Math.floor(now / bucketMs) * bucketMs + bucketMs;
  const start = end - 60 * bucketMs;
  const buckets = Array.from({ length: 60 }, (_, index) => ({
    t: start + index * bucketMs,
    time: clock(start + index * bucketMs),
    rate: 0,
  }));
  for (const batch of batches) {
    const index = Math.floor((batch.t - start) / bucketMs);
    if (index >= 0 && index < buckets.length) buckets[index].rate += batch.count / (bucketMs / 1000);
  }
  return buckets;
}

function errorSeries(stats, now) {
  const buckets = new Map();
  for (let offset = 29; offset >= 0; offset -= 1) {
    const minute = Math.floor((now - offset * 60000) / 60000) * 60000;
    buckets.set(minute, {
      time: new Date(minute).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      errors: 0,
    });
  }
  for (const row of stats) {
    if (row.level !== "ERROR" && row.level !== "CRITICAL") continue;
    const minute = Math.floor(new Date(row.minute).getTime() / 60000) * 60000;
    const bucket = buckets.get(minute);
    if (bucket) bucket.errors += Number(row.count) || 0;
  }
  return [...buckets.values()];
}

function clock(timestamp) {
  return new Date(timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function uptime(bootTime) {
  if (bootTime == null) return null;
  const raw = typeof bootTime === "number" ? (bootTime > 1e12 ? bootTime : bootTime * 1000) : new Date(bootTime).getTime();
  if (!Number.isFinite(raw)) return null;
  const seconds = Math.max(0, (Date.now() - raw) / 1000);
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`;
}

function inventoryItemText(kind, item) {
  if (typeof item === "string") return item;
  if (kind === "users") return [item.name, item.terminal, item.host].filter(Boolean).join(" · ") || "Unknown session";
  if (kind === "services") return [`:${item.port}`, item.process].filter(Boolean).join(" · ");
  return String(item.name || item.device || item.value || "Unknown");
}

function Meter({ label, value }) {
  const percent = value == null ? 0 : Math.max(0, Math.min(100, Number(value)));
  const tone = percent > 90 ? "high" : percent > 75 ? "medium" : "ok";
  return (
    <div className="meter">
      <div className="meter-label"><span>{label}</span><span>{value == null ? "Unavailable" : `${Number(value).toFixed(1)}%`}</span></div>
      <div className="meter-track"><div className={`meter-fill meter-${tone}`} style={{ width: `${percent}%` }} /></div>
    </div>
  );
}

function useNow(interval = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), interval);
    return () => clearInterval(timer);
  }, [interval]);
  return now;
}

export default function Live() {
  const { hostId: routeHost } = useParams();
  const navigate = useNavigate();
  const {
    series, latest, seed, active, version, bump, logLines, logBatches, seedLogs,
  } = useLive();
  const now = useNow();
  const [current, setCurrent] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [visible, setVisible] = useState({ cpu: true, mem: true, disk: true });
  const [inventoryRecord, setInventoryRecord] = useState(null);
  const [inventoryError, setInventoryError] = useState("");
  const [logSeedError, setLogSeedError] = useState("");
  const [logLevel, setLogLevel] = useState("ALL");
  const [logSearch, setLogSearch] = useState("");
  const [followLive, setFollowLive] = useState(true);
  const [openInventoryList, setOpenInventoryList] = useState(null);
  const terminalRef = useRef(null);

  const hostsQ = usePoll(() => api("/hosts"), 5000, [version]);
  const settingsQ = usePoll(() => api("/settings"), 60000);
  const overviewQ = usePoll(() => api("/overview"), 15000, [version]);
  const logStatsQ = usePoll(() => api("/logs/stats?minutes=30"), 15000);
  const limits = useMemo(
    () => Object.fromEntries((settingsQ.data || []).map((setting) => [setting.name, setting.value])),
    [settingsQ.data],
  );

  useEffect(() => {
    api("/hosts/current").then(setCurrent).catch(() => setCurrent({ host_id: null, matched: false }));
  }, []);

  const hosts = (hostsQ.data || []).filter((machine) => machine.host_id !== "dashboard");
  const selected = routeHost || current?.host_id || hosts[0]?.host_id || null;
  const host = hosts.find((machine) => machine.host_id === selected);
  const isThisDevice = current?.matched && current.host_id === selected;
  const anomaliesQ = usePoll(
    () => (selected ? api(`/anomalies?host_id=${encodeURIComponent(selected)}&limit=500`) : Promise.resolve([])),
    10000,
    [version, selected],
  );

  useEffect(() => {
    if (!selected) return undefined;
    let cancelled = false;
    setInventoryRecord(null);
    setInventoryError("");
    const fetchInventory = () => {
      api(`/hosts/${encodeURIComponent(selected)}/inventory`)
        .then((record) => {
          if (!cancelled) {
            setInventoryRecord(record);
            setInventoryError("");
          }
        })
        .catch((error) => {
          if (!cancelled) setInventoryError(error.message);
        });
    };
    fetchInventory();
    const timer = setInterval(fetchInventory, 60000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [selected]);

  useEffect(() => {
    let cancelled = false;
    api("/logs?limit=200")
      .then((rows) => {
        if (cancelled) return;
        const byHost = new Map();
        for (const row of rows) {
          const hostId = row.host_id || "unknown";
          byHost.set(hostId, [...(byHost.get(hostId) || []), row]);
        }
        for (const [hostId, lines] of byHost) seedLogs(hostId, lines);
        setLogSeedError("");
      })
      .catch((error) => !cancelled && setLogSeedError(error.message));
    return () => {
      cancelled = true;
    };
  }, [seedLogs]);

  useEffect(() => {
    if (!selected) return;
    api(`/metrics/${encodeURIComponent(selected)}?minutes=10`).then((rows) => seed(selected, rows)).catch(() => {});
  }, [selected, seed]);

  useEffect(() => {
    if (!openInventoryList) return undefined;
    const closeOnOutsideClick = (event) => {
      if (!event.target.closest(".inventory-chip-wrap")) setOpenInventoryList(null);
    };
    const closeOnEscape = (event) => {
      if (event.key === "Escape") setOpenInventoryList(null);
    };
    document.addEventListener("pointerdown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [openInventoryList]);

  const points = series[selected] || [];
  const last = latest[selected];
  const inventory = inventoryRecord?.inventory;
  const lastT = points.length ? points[points.length - 1].t : null;
  const stale = !lastT || now - lastT > OFFLINE_MS;
  const chart = useMemo(() => points.map((point) => ({ ...point, time: clock(point.t) })), [points]);
  const spark = chart.slice(-60);
  const anomalies = anomaliesQ.data || [];
  const scoreChart = useMemo(() => scoreSeries(chart), [chart]);
  const markers = useMemo(() => anomalyMarkers(anomalies, chart), [anomalies, chart]);
  const scoreMarkers = useMemo(() => anomalyMarkers(anomalies, scoreChart, "score"), [anomalies, scoreChart]);
  const minuteBars = useMemo(() => perMinute(anomalies, now), [anomalies, now]);
  const logsPerSecond = useMemo(() => logRateSeries(logBatches, now), [logBatches, now]);
  const errorsPerMinute = useMemo(() => errorSeries(logStatsQ.data || [], now), [logStatsQ.data, now]);
  const onlineCount = hosts.filter((machine) => machine.online).length;
  const openCount = active.filter((alert) => alert.status === "open").length;
  const logsLastMinute = logBatches
    .filter((batch) => batch.t >= now - 60000)
    .reduce((sum, batch) => sum + batch.count, 0);

  const allLogs = useMemo(() => Object.entries(logLines)
    .flatMap(([hostId, lines]) => lines.map((line) => ({ ...line, host_id: line.host_id || hostId })))
    .sort((a, b) => new Date(a.ts).getTime() - new Date(b.ts).getTime())
    .slice(-500), [logLines]);
  const logCounts = useMemo(() => allLogs.reduce((counts, line) => {
    const level = String(line.level || "INFO").toUpperCase();
    counts.ALL += 1;
    if (level === "INFO") counts.INFO += 1;
    if (level === "WARNING") counts.WARNING += 1;
    if (level === "ERROR" || level === "CRITICAL") counts.ERROR += 1;
    return counts;
  }, { ALL: 0, INFO: 0, WARNING: 0, ERROR: 0 }), [allLogs]);
  const filteredLogs = useMemo(() => {
    const query = logSearch.trim().toLowerCase();
    return allLogs.filter((line) => {
      const level = String(line.level || "INFO").toUpperCase();
      const levelMatch = logLevel === "ALL"
        || (logLevel === "ERROR" ? level === "ERROR" || level === "CRITICAL" : level === logLevel);
      const textMatch = !query || [line.host_id, line.source, line.level, line.message]
        .some((value) => String(value || "").toLowerCase().includes(query));
      return levelMatch && textMatch;
    });
  }, [allLogs, logLevel, logSearch]);

  useEffect(() => {
    if (followLive && terminalRef.current) terminalRef.current.scrollTop = terminalRef.current.scrollHeight;
  }, [filteredLogs, followLive]);

  const inventoryLists = [
    { key: "usb", label: "USB devices", kind: "usb", items: Array.isArray(inventory?.usb_devices) ? inventory.usb_devices : [] },
    { key: "gpu", label: "GPUs", kind: "gpu", items: Array.isArray(inventory?.gpus) ? inventory.gpus : [] },
    { key: "users", label: "Logged-in users", kind: "users", items: Array.isArray(inventory?.logged_in_users) ? inventory.logged_in_users : [] },
    { key: "services", label: "Listening services", kind: "services", items: Array.isArray(inventory?.listening_services) ? inventory.listening_services : [] },
    { key: "docker", label: "Docker containers", kind: "docker", items: Array.isArray(inventory?.docker_containers) ? inventory.docker_containers : [] },
  ];
  const disks = Array.isArray(inventory?.disks) ? inventory.disks : [];
  const activeInterfaces = (Array.isArray(inventory?.network) ? inventory.network : []).filter((item) => item.is_up);
  const temperatures = inventory?.temperatures && typeof inventory.temperatures === "object" ? Object.entries(inventory.temperatures) : [];
  const logBatchesInMinute = logsLastMinute;
  const recentAlertCount = active.filter((alert) => alert.host_id === selected).length;

  let state = "ok";
  if (!host || stale) state = "off";
  else if (active.some((alert) => alert.host_id === selected && alert.severity === "HIGH" && alert.status === "open")) state = "crit";
  else if (active.some((alert) => alert.host_id === selected && alert.status === "open")) state = "warn";
  else if (active.some((alert) => alert.host_id === selected && alert.predicted)) state = "watch";

  const hero = {
    ok: { icon: "🛡️", title: "All systems normal", sub: "Every reading is inside its normal range for this machine." },
    watch: { icon: "📈", title: "Trend warning", sub: active.find((alert) => alert.host_id === selected && alert.predicted)?.explanation },
    warn: { icon: "⚠️", title: `${recentAlertCount} active alert${recentAlertCount === 1 ? "" : "s"}`, sub: "Review the live alert feed for details." },
    crit: { icon: "🚨", title: "Critical anomaly", sub: active.find((alert) => alert.host_id === selected && alert.severity === "HIGH")?.explanation },
    off: {
      icon: "📴",
      title: host ? "No live data" : "Nothing monitored yet",
      sub: host
        ? `The agent on ${selected} has not sent anything for ${ago(host.last_seen)}. Start it again to see live graphs.`
        : "Add the computer you are using and its real metrics will appear here.",
    },
  }[state];

  const pick = useCallback((id) => navigate(id ? `/live/${id}` : "/"), [navigate]);
  const act = async (id, action) => {
    try {
      await api(`/alerts/${id}/${action}`, { method: "POST" });
      toast.success(action === "ack" ? "Acknowledged" : "Resolved");
      bump();
    } catch (error) {
      toast.error(error.message);
    }
  };
  const learning = host && !host.baseline_ready;
  const learnPct = host ? Math.min(100, Math.round((host.baseline_samples / (host.baseline_target || 150)) * 100)) : 0;
  const processes = last?.top_processes || [];
  const maxProcCpu = Math.max(100, ...processes.map((process) => Number(process.cpu) || 0));
  const cpuCores = Array.isArray(last?.cpu_per_core)
    ? last.cpu_per_core.map((value, index) => ({ core: `Core ${index}`, cpu: Number(value) || 0 }))
    : [];
  const anomalyTypes = (overviewQ.data?.by_type || []).map((item) => ({ name: item.anomaly_type, value: Number(item.n) || 0 }));
  const bootTime = inventory?.boot_time ?? host?.boot_time;

  return (
    <div className="page">
      <div className="host-switch">
        {hosts.map((machine) => (
          <button key={machine.host_id} className={`host-pill ${machine.host_id === selected ? "active" : ""}`} onClick={() => pick(machine.host_id)}>
            <span className={`dot ${machine.online ? "dot-on" : "dot-off"}`} />
            {machine.host_id}
            {current?.matched && current.host_id === machine.host_id && <span className="me">THIS DEVICE</span>}
          </button>
        ))}
        {!current?.matched && <button className="host-pill" onClick={() => setShowAdd(true)}>＋ Monitor this device</button>}
      </div>

      <section className={`hero hero-${state}`}>
        <div>
          <div className="hero-eyebrow">
            {isThisDevice ? "This device" : selected ? "Machine" : "Welcome"}
            {selected && <b style={{ color: "var(--text)" }}>{selected}</b>}
            {!stale && <span className="live-pill"><span className="dot dot-on" />LIVE · {Math.max(0, Math.round((now - lastT) / 1000))}s</span>}
          </div>
          <div className="hero-title">{hero.title}</div>
          <div className="hero-sub">{hero.sub}</div>
          {host && (
            <div className="hero-meta">
              {host.hostname && <span>Host <b>{host.hostname}</b></span>}
              {host.os && <span>OS <b>{host.os}</b></span>}
              {host.cpu_count && <span>CPU <b>{host.cpu_count} cores</b></span>}
              {host.mem_total_gb && <span>RAM <b>{host.mem_total_gb} GB</b></span>}
              {bootTime != null && <span>Uptime <b>{uptime(bootTime) || "Unavailable"}</b></span>}
            </div>
          )}
          {learning && !stale && (
            <>
              <div className="hero-meta"><span>Learning normal behaviour: <b>{learnPct}%</b>. Rules are active.</span></div>
              <div className="learn-bar"><div className="learn-fill" style={{ width: `${learnPct}%` }} /></div>
            </>
          )}
          {!host && <button className="btn btn-primary" style={{ marginTop: 14 }} onClick={() => setShowAdd(true)}>＋ Monitor this device</button>}
          <div className="hero-counter-grid">
            <div className="hero-counter"><strong>{overviewQ.data?.anomalies_today ?? "—"}</strong><span>Anomalies today</span></div>
            <div className="hero-counter"><strong>{openCount}</strong><span>Open alerts</span></div>
            <div className="hero-counter"><strong>{logBatchesInMinute}</strong><span>Log lines/min</span></div>
            <div className="hero-counter"><strong>{hostsQ.data ? `${onlineCount}/${hosts.length}` : "—"}</strong><span>Machines online</span></div>
          </div>
        </div>
        <div className="hero-icon">{hero.icon}</div>
      </section>

      <ErrorNote error={overviewQ.error || hostsQ.error} />

      {selected && (
        <>
          <section className="card system-card">
            <div className="card-head">
              <div>
                <h2>This system</h2>
                <div className="tiny muted">{inventory?.hostname || host?.hostname || selected}</div>
              </div>
              <span className="tiny muted">
                {inventoryRecord?.inventory_at ? `Updated ${ago(inventoryRecord.inventory_at)}` : "Waiting for inventory"}
              </span>
            </div>
            <ErrorNote error={inventoryError} />
            {!inventory ? <Empty>System inventory will appear with the agent's next update.</Empty> : (
              <>
                <div className="system-facts">
                  <div><span>CPU model</span><strong>{inventory.cpu_model || "Unavailable"}</strong>
                    {inventory.cpu_max_mhz != null && <small>{Number(inventory.cpu_max_mhz).toLocaleString()} MHz max</small>}</div>
                  <div><span>Cores</span><strong>{inventory.cores_physical ?? "—"} physical · {inventory.cores_logical ?? "—"} logical</strong></div>
                  <div><span>Memory</span><strong>{inventory.ram_total_gb != null ? `${inventory.ram_total_gb} GB RAM` : "Unavailable"}</strong>
                    {inventory.swap_total_gb != null && <small>{inventory.swap_total_gb} GB swap</small>}</div>
                  <div><span>Operating system</span><strong>{inventory.os || "Unavailable"}</strong>
                    <small>{[inventory.kernel, inventory.architecture].filter(Boolean).join(" · ") || " "}</small></div>
                  <div><span>Uptime</span><strong>{uptime(bootTime) || "Unavailable"}</strong></div>
                </div>

                <div className="system-detail-grid">
                  <div className="system-detail">
                    <h3>Disks</h3>
                    {disks.length ? disks.map((disk, index) => (
                      <div className="system-disk" key={`${disk.device}-${disk.mountpoint}-${index}`}>
                        <div className="system-disk-head">
                          <b>{disk.device || "Disk"}</b><span>{disk.total_gb != null ? `${disk.total_gb} GB` : ""} {disk.fstype || ""}</span>
                        </div>
                        <Meter label={disk.mountpoint || "Mount"} value={disk.used_percent} />
                      </div>
                    )) : <p className="muted small">No disks reported.</p>}
                  </div>
                  <div className="system-detail">
                    <h3>Network interfaces up</h3>
                    {activeInterfaces.length ? activeInterfaces.map((iface) => (
                      <div className="system-interface" key={iface.name}>
                        <b>{iface.name}</b>
                        <span>{iface.ipv4 || "No IPv4"}</span>
                        <span>{iface.speed_mbps ? `${iface.speed_mbps} Mbps` : "Speed unavailable"}</span>
                      </div>
                    )) : <p className="muted small">No active interfaces reported.</p>}
                  </div>
                </div>

                <div className="system-extras">
                  <div className="system-extra"><span>Battery</span><b>
                    {inventory.battery
                      ? `${inventory.battery.percent ?? "—"}% · ${inventory.battery.plugged == null ? "power status unknown" : inventory.battery.plugged ? "plugged in" : "on battery"}`
                      : "Not detected"}
                  </b></div>
                  <div className="system-extra system-temperatures"><span>Temperatures</span>
                    <b>{temperatures.length
                      ? temperatures.map(([sensor, value]) => `${sensor}: ${value}°C`).join(" · ")
                      : "Unavailable"}</b>
                  </div>
                </div>

                <div className="inventory-chip-row">
                  {inventoryLists.map((item) => (
                    <div className="inventory-chip-wrap" key={item.key}>
                      <button
                        type="button"
                        className={`inventory-chip ${openInventoryList === item.key ? "active" : ""}`}
                        aria-expanded={openInventoryList === item.key}
                        onClick={() => setOpenInventoryList(openInventoryList === item.key ? null : item.key)}
                      >
                        {item.label}<b>{item.items.length}</b>
                      </button>
                      {openInventoryList === item.key && (
                        <div className="inventory-popover" role="dialog" aria-label={item.label}>
                          <div className="inventory-popover-head">
                            <b>{item.label}</b>
                            <button type="button" onClick={() => setOpenInventoryList(null)} aria-label="Close list">×</button>
                          </div>
                          {item.items.length ? (
                            <ul>{item.items.map((entry, index) => <li key={`${item.key}-${index}`}>{inventoryItemText(item.kind, entry)}</li>)}</ul>
                          ) : <p className="muted small">None detected.</p>}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>

          <div className="live-grid">
            <div className="live-main">
              <div className="gauges">
                <Gauge label="CPU" value={last?.cpu} max={100} limit={limits.cpu ?? 90} spark={spark} sparkKey="cpu" />
                <Gauge label="Memory" value={last?.mem} max={100} limit={limits.mem ?? 90} spark={spark} sparkKey="mem" />
                <Gauge label="Disk" value={last?.disk} max={100} limit={limits.disk ?? 90} spark={spark} sparkKey="disk" />
                <Gauge
                  label="Response time"
                  value={last?.resp_ms}
                  unit=" ms"
                  digits={0}
                  max={Math.max((limits.resp_ms ?? 2000) * 1.25, last?.resp_ms || 0)}
                  limit={limits.resp_ms ?? 2000}
                  spark={spark}
                  sparkKey="resp_ms"
                />
                {last?.temp_c != null && (
                  <Gauge label="Temperature" value={last.temp_c} max={120} unit=" °C" digits={1} spark={spark} sparkKey="temp_c" />
                )}
              </div>

              <section className="card chart-card">
                <div className="card-head">
                  <div>
                    <h2>Live anomaly score</h2>
                    <span className="tiny muted">Rolling score against the previous 150 readings · threshold 3</span>
                  </div>
                  <span className="score-current">{scoreChart.at(-1)?.score?.toFixed(1) ?? "0.0"}</span>
                </div>
                {scoreChart.length < 2 ? <Empty>Waiting for live readings…</Empty> : (
                  <ResponsiveContainer width="100%" height={320}>
                    <AreaChart data={scoreChart} margin={{ top: 10, right: 12, left: -18, bottom: 0 }}>
                      <defs>
                        <linearGradient id="score-fill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="#dc2626" stopOpacity={0.28} />
                          <stop offset={SCORE_THRESHOLD_OFFSET} stopColor="#dc2626" stopOpacity={0.2} />
                          <stop offset={SCORE_THRESHOLD_OFFSET} stopColor="#2563eb" stopOpacity={0.2} />
                          <stop offset="100%" stopColor="#2563eb" stopOpacity={0.04} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={11} minTickGap={50} tickLine={false} />
                      <YAxis domain={[SCORE_MIN, SCORE_MAX]} ticks={[0, 2, 4, 6, 8, 10]} stroke={AXIS} fontSize={11} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value) => [Number(value).toFixed(2), "Anomaly score"]} />
                      <ReferenceLine
                        y={SCORE_THRESHOLD}
                        stroke="#dc2626"
                        strokeDasharray="5 4"
                        label={{ value: "anomaly threshold", position: "insideTopRight", fill: "#dc2626", fontSize: 11 }}
                      />
                      <Area
                        type="monotone"
                        dataKey="score"
                        name="Anomaly score"
                        stroke="#2563eb"
                        strokeWidth={2.5}
                        fill="url(#score-fill)"
                        isAnimationActive={false}
                        dot={false}
                      />
                      {scoreMarkers.map((marker) => (
                        <ReferenceDot key={`${marker.time}-${marker.label}`} x={marker.time} y={marker.y} r={5} fill="#dc2626" stroke="#fff" strokeWidth={2} />
                      ))}
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </section>

              <section className="card chart-card">
                <div className="card-head">
                  <div><h2>CPU · Memory · Disk</h2><span className="tiny muted">Live readings · red dots are detector anomalies</span></div>
                  <div className="legend-toggle">
                    {SERIES.map((item) => (
                      <button key={item.key} className={visible[item.key] ? "on" : ""} onClick={() => setVisible({ ...visible, [item.key]: !visible[item.key] })}>
                        <i style={{ background: item.color }} />{item.name}
                      </button>
                    ))}
                  </div>
                </div>
                {chart.length < 2 ? <Empty>Waiting for live readings…</Empty> : (
                  <ResponsiveContainer width="100%" height={280}>
                    <AreaChart data={chart} margin={{ top: 10, right: 10, left: -18, bottom: 0 }}>
                      <defs>
                        {SERIES.map((item) => (
                          <linearGradient key={item.key} id={`activity-fill-${item.key}`} x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={item.color} stopOpacity={0.18} />
                            <stop offset="100%" stopColor={item.color} stopOpacity={0} />
                          </linearGradient>
                        ))}
                      </defs>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={11} minTickGap={50} tickLine={false} />
                      <YAxis domain={[0, 100]} stroke={AXIS} fontSize={11} unit="%" tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value, name) => [`${Number(value).toFixed(1)}%`, name]} />
                      <ReferenceLine y={limits.cpu ?? 90} stroke="#dc2626" strokeDasharray="5 4" />
                      {SERIES.filter((item) => visible[item.key]).map((item) => (
                        <Area
                          key={item.key}
                          type="monotone"
                          dataKey={item.key}
                          name={item.name}
                          stroke={item.color}
                          strokeWidth={2.5}
                          fill={`url(#activity-fill-${item.key})`}
                          isAnimationActive={false}
                          dot={false}
                          connectNulls
                        />
                      ))}
                      {markers.map((marker) => (
                        <ReferenceDot
                          key={`${marker.time}-${marker.label}`}
                          x={marker.time}
                          y={marker.y}
                          r={marker.severity === "HIGH" ? 7 : 5}
                          fill={SEV_COLOR[marker.severity]}
                          stroke="#fff"
                          strokeWidth={2}
                        />
                      ))}
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </section>

              <section className="card log-stream-card">
                <div className="card-head">
                  <div><h2>Live log stream</h2><span className="tiny muted">Real lines from monitored machines · {allLogs.length}/500 retained</span></div>
                  {!followLive && <button className="btn btn-small btn-primary" onClick={() => setFollowLive(true)}>Resume live</button>}
                </div>
                <ErrorNote error={logSeedError} />
                <div className="log-controls">
                  <div className="log-filters">
                    {[
                      ["ALL", "All"],
                      ["INFO", "INFO"],
                      ["WARNING", "WARNING"],
                      ["ERROR", "ERROR"],
                    ].map(([value, label]) => (
                      <button key={value} className={`log-filter ${logLevel === value ? "active" : ""}`} onClick={() => setLogLevel(value)}>
                        {label}<span>{logCounts[value]}</span>
                      </button>
                    ))}
                  </div>
                  <input type="search" value={logSearch} onChange={(event) => setLogSearch(event.target.value)} placeholder="Search logs…" aria-label="Search logs" />
                </div>
                <div
                  className="terminal-body"
                  ref={terminalRef}
                  onScroll={(event) => {
                    const element = event.currentTarget;
                    setFollowLive(element.scrollHeight - element.scrollTop - element.clientHeight < 28);
                  }}
                >
                  {filteredLogs.length === 0 ? <div className="terminal-empty">Waiting for real log lines…</div> : filteredLogs.map((line, index) => {
                    const level = String(line.level || "INFO").toUpperCase();
                    const timestamp = new Date(line.ts).getTime();
                    return (
                      <div className={`terminal-line terminal-${level.toLowerCase()}`} key={`${line.id || line.ts}-${line.host_id}-${line.source}-${index}`}>
                        <span className="terminal-time">{Number.isFinite(timestamp) ? clock(timestamp) : "--:--:--"}</span>
                        <span className="terminal-machine">{line.host_id || "unknown"}</span>
                        <span className="terminal-source">{line.source || "log"}</span>
                        <b className="terminal-level">{level}</b>
                        <span className="terminal-message">{line.message}</span>
                      </div>
                    );
                  })}
                </div>
              </section>

              <div className="chart-pair">
                <section className="card chart-card">
                  <div className="card-head"><h2>Log lines per second · last 5 min</h2></div>
                  <ResponsiveContainer width="100%" height={230}>
                    <AreaChart data={logsPerSecond} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <defs>
                        <linearGradient id="log-rate-fill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="#2563eb" stopOpacity={0.25} />
                          <stop offset="100%" stopColor="#2563eb" stopOpacity={0.03} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={42} tickLine={false} />
                      <YAxis stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value) => [`${Number(value).toFixed(1)} lines/s`, "Log rate"]} />
                      <Area type="monotone" dataKey="rate" name="Log lines/s" stroke="#2563eb" strokeWidth={2.5} fill="url(#log-rate-fill)" isAnimationActive={false} dot={false} />
                    </AreaChart>
                  </ResponsiveContainer>
                </section>

                <section className="card chart-card">
                  <div className="card-head"><h2>Errors per minute</h2></div>
                  <ErrorNote error={logStatsQ.error} />
                  <ResponsiveContainer width="100%" height={230}>
                    <BarChart data={errorsPerMinute} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={30} tickLine={false} />
                      <YAxis allowDecimals={false} stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} />
                      <Bar dataKey="errors" name="Errors" fill="#dc2626" isAnimationActive={false} radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </section>
              </div>

              <div className="chart-pair">
                <section className="card chart-card">
                  <div className="card-head"><h2>Network · KB/s</h2></div>
                  <ResponsiveContainer width="100%" height={230}>
                    <AreaChart data={chart} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={42} tickLine={false} />
                      <YAxis stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value, name) => [`${Number(value).toFixed(1)} KB/s`, name]} />
                      <Legend iconSize={9} wrapperStyle={{ fontSize: 11 }} />
                      <Area type="monotone" dataKey="net_in" name="In" stroke="#2563eb" strokeWidth={2.5} fill="#2563eb22" isAnimationActive={false} dot={false} connectNulls />
                      <Area type="monotone" dataKey="net_out" name="Out" stroke="#7c3aed" strokeWidth={2.5} fill="#7c3aed22" isAnimationActive={false} dot={false} connectNulls />
                    </AreaChart>
                  </ResponsiveContainer>
                </section>

                <section className="card chart-card">
                  <div className="card-head"><h2>Disk read / write · KB/s</h2></div>
                  <ResponsiveContainer width="100%" height={230}>
                    <AreaChart data={chart} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={42} tickLine={false} />
                      <YAxis stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value, name) => [`${Number(value).toFixed(1)} KB/s`, name]} />
                      <Legend iconSize={9} wrapperStyle={{ fontSize: 11 }} />
                      <Area type="monotone" dataKey="disk_read_kbps" name="Read" stroke="#0891b2" strokeWidth={2.5} fill="#0891b222" isAnimationActive={false} dot={false} connectNulls />
                      <Area type="monotone" dataKey="disk_write_kbps" name="Write" stroke="#d97706" strokeWidth={2.5} fill="#d9770622" isAnimationActive={false} dot={false} connectNulls />
                    </AreaChart>
                  </ResponsiveContainer>
                </section>
              </div>

              <section className="card chart-card">
                <div className="card-head"><h2>Per-core CPU</h2><span className="tiny muted">Bars turn red above 90%</span></div>
                {cpuCores.length === 0 ? <Empty>Per-core readings will appear with the next live metric.</Empty> : (
                  <ResponsiveContainer width="100%" height={220}>
                    <BarChart data={cpuCores} margin={{ top: 8, right: 10, left: -18, bottom: 0 }}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="core" stroke={AXIS} fontSize={10} tickLine={false} />
                      <YAxis domain={[0, 100]} unit="%" stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} formatter={(value) => [`${Number(value).toFixed(1)}%`, "CPU"]} />
                      <Bar dataKey="cpu" name="CPU" isAnimationActive={false} radius={[3, 3, 0, 0]}>
                        {cpuCores.map((core) => <Cell key={core.core} fill={core.cpu > 90 ? "#dc2626" : "#2563eb"} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                )}
              </section>

              <div className="chart-pair">
                <section className="card chart-card">
                  <div className="card-head">
                    <div><h2>Anomalies per minute · last 30 min</h2><span className="tiny muted">{anomalies.length} detections on {selected}</span></div>
                  </div>
                  <ErrorNote error={anomaliesQ.error} />
                  <ResponsiveContainer width="100%" height={250}>
                    <BarChart data={minuteBars} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
                      <CartesianGrid stroke={GRID} vertical={false} />
                      <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={30} tickLine={false} />
                      <YAxis allowDecimals={false} stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                      <Tooltip {...TOOLTIP} />
                      <Legend iconSize={9} wrapperStyle={{ fontSize: 11 }} />
                      <Bar dataKey="HIGH" stackId="severity" fill={SEV_COLOR.HIGH} isAnimationActive={false} />
                      <Bar dataKey="MEDIUM" stackId="severity" fill={SEV_COLOR.MEDIUM} isAnimationActive={false} />
                      <Bar dataKey="LOW" stackId="severity" fill={SEV_COLOR.LOW} isAnimationActive={false} radius={[3, 3, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </section>

                <section className="card chart-card">
                  <div className="card-head"><h2>Anomalies by type · 24 h</h2></div>
                  <ErrorNote error={overviewQ.error} />
                  {anomalyTypes.length === 0 ? <Empty>No anomalies in the last 24 hours.</Empty> : (
                    <ResponsiveContainer width="100%" height={250}>
                      <PieChart>
                        <Tooltip {...TOOLTIP} formatter={(value, name) => [value, name]} />
                        <Legend iconSize={9} wrapperStyle={{ fontSize: 11 }} />
                        <Pie data={anomalyTypes} dataKey="value" nameKey="name" innerRadius={55} outerRadius={82} paddingAngle={2} isAnimationActive={false}>
                          {anomalyTypes.map((item, index) => <Cell key={`${item.name}-${index}`} fill={TYPE_COLORS[index % TYPE_COLORS.length]} />)}
                        </Pie>
                      </PieChart>
                    </ResponsiveContainer>
                  )}
                </section>
              </div>
            </div>

            <aside className="live-side">
              <section className="card">
                <div className="card-head"><h2>Live alerts</h2>{active.length > 0 && <span className="badge state-offline">{active.length}</span>}</div>
                <div className="feed">
                  {active.length === 0 && <div className="empty">No open alerts. Everything is normal.</div>}
                  {active.slice(0, 12).map((alert) => (
                    <div key={alert.id} className={`feed-item f-${alert.severity.toLowerCase()} ${alert.status === "acknowledged" ? "f-ack" : ""}`}>
                      <div className="feed-top">
                        <span><SeverityBadge severity={alert.severity} predicted={alert.predicted} /> <b style={{ color: "var(--text)" }}>{alert.host_id}</b> · {alert.anomaly_type}</span>
                        <span>{ago(alert.last_seen)}{alert.repeat_count > 1 ? ` · ×${alert.repeat_count}` : ""}</span>
                      </div>
                      <div className="feed-text">{alert.explanation}</div>
                      <div className="feed-actions">
                        {alert.status === "open" && <button className="btn btn-small" onClick={() => act(alert.id, "ack")}>Acknowledge</button>}
                        <button className="btn btn-small btn-primary" onClick={() => act(alert.id, "resolve")}>Resolve</button>
                      </div>
                    </div>
                  ))}
                </div>
              </section>

              <section className="card">
                <div className="card-head"><h2>Busiest processes</h2><span className="tiny muted">CPU % · live</span></div>
                {processes.length === 0 ? <div className="empty">Appears with the next reading.</div> : processes.map((process, index) => (
                  <div key={`${process.name}-${index}`} className="proc-row">
                    <span className="proc-name" title={process.name}>{process.name}</span>
                    <div className="proc-bar"><div style={{ width: `${Math.min(100, (process.cpu / maxProcCpu) * 100)}%` }} /></div>
                    <span className="proc-val">{Number(process.cpu).toFixed(1)}%</span>
                  </div>
                ))}
              </section>
            </aside>
          </div>
        </>
      )}

      {showAdd && (
        <MonitorDevice
          onClose={() => setShowAdd(false)}
          onConnected={(hostId) => {
            setShowAdd(false);
            setCurrent({ host_id: hostId, matched: true });
            hostsQ.reload();
            pick(hostId);
          }}
        />
      )}
    </div>
  );
}
