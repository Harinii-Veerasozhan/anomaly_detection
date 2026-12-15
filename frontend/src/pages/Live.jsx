import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import toast from "react-hot-toast";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Legend, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from "recharts";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useLive } from "../live.jsx";
import Gauge from "../components/Gauge.jsx";
import MonitorDevice from "../components/MonitorDevice.jsx";
import { SeverityBadge } from "../components/ui.jsx";
import { ago, usePoll } from "../util.js";

const OFFLINE_MS = 30000;
const SERIES = [
  { key: "cpu", name: "CPU", color: "#2563eb" },
  { key: "mem", name: "Memory", color: "#7c3aed" },
  { key: "disk", name: "Disk", color: "#0891b2" },
];
const SEV_COLOR = { HIGH: "#dc2626", MEDIUM: "#d97706", LOW: "#ca8a04" };
const GRID = "#eef2f7";
const AXIS = "#94a3b8";
const TOOLTIP = {
  contentStyle: { background: "#ffffff", border: "1px solid #e3e8f0", borderRadius: 8, color: "#0f172a", fontSize: 12 },
  labelStyle: { color: "#64748b" },
};

// Put every detected anomaly on the nearest reading of the live chart.
function anomalyMarkers(anomalies, chart) {
  if (!chart.length) return [];
  const first = chart[0].t;
  const out = new Map();
  for (const a of anomalies) {
    const t = new Date(a.ts).getTime();
    if (t < first - 5000) continue;
    let best = chart[chart.length - 1];
    let lo = 0;
    let hi = chart.length - 1;
    while (lo <= hi) {   // binary search for the closest point in time
      const mid = (lo + hi) >> 1;
      if (chart[mid].t < t) lo = mid + 1; else hi = mid - 1;
    }
    for (const i of [lo - 1, lo]) {
      if (chart[i] && Math.abs(chart[i].t - t) < Math.abs(best.t - t)) best = chart[i];
    }
    const key = ["cpu", "mem", "disk"].includes(a.top_feature || a.anomaly_type) ? (a.top_feature || a.anomaly_type) : "cpu";
    const prev = out.get(best.time);
    if (!prev || (a.severity === "HIGH" && prev.severity !== "HIGH")) {
      out.set(best.time, { time: best.time, y: best[key] ?? best.cpu, severity: a.severity, label: a.anomaly_type });
    }
  }
  return [...out.values()];
}

function perMinute(anomalies, now) {
  const buckets = new Map();
  for (let i = 29; i >= 0; i -= 1) {
    const m = Math.floor((now - i * 60000) / 60000) * 60000;
    buckets.set(m, { time: new Date(m).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }), HIGH: 0, MEDIUM: 0, LOW: 0 });
  }
  for (const a of anomalies) {
    const m = Math.floor(new Date(a.ts).getTime() / 60000) * 60000;
    const b = buckets.get(m);
    if (b) b[a.severity] += 1;
  }
  return [...buckets.values()];
}

const clock = (t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

function uptime(boot) {
  if (!boot) return null;
  const s = Math.max(0, (Date.now() - new Date(boot).getTime()) / 1000);
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

export default function Live() {
  const { hostId: routeHost } = useParams();
  const navigate = useNavigate();
  const { isAdmin } = useAuth();
  const { series, latest, seed, active, version, bump, logLines, seedLogs } = useLive();
  const now = useNow();
  const [current, setCurrent] = useState(null);       // what /hosts/current said
  const [showAdd, setShowAdd] = useState(false);
  const [visible, setVisible] = useState({ cpu: true, mem: true, disk: true });
  const [inventoryRecord, setInventoryRecord] = useState(null);

  const hostsQ = usePoll(() => api("/hosts"), 10000, [version]);
  const settingsQ = usePoll(() => api("/settings"), 60000);
  const limits = useMemo(
    () => Object.fromEntries((settingsQ.data || []).map((s) => [s.name, s.value])),
    [settingsQ.data]);

  // Which machine is this browser on?
  useEffect(() => {
    api("/hosts/current").then(setCurrent).catch(() => setCurrent({ host_id: null, matched: false }));
  }, []);

  const hosts = (hostsQ.data || []).filter((h) => h.host_id !== "dashboard");
  const selected = routeHost || current?.host_id || hosts[0]?.host_id || null;
  const host = hosts.find((h) => h.host_id === selected);
  const isThisDevice = current?.matched && current.host_id === selected;
  const anomaliesQ = usePoll(
    () => (selected ? api(`/anomalies?host_id=${selected}&limit=500`) : Promise.resolve([])),
    10000, [version, selected]);

  // History for the selected machine (the live stream then keeps it moving).
  useEffect(() => {
    if (!selected) return;
    api(`/metrics/${selected}?minutes=10`).then((rows) => seed(selected, rows)).catch(() => {});
  }, [selected, seed]);

  useEffect(() => {
    if (!selected) return undefined;
    let cancelled = false;
    setInventoryRecord(null);
    const fetchInventory = () => {
      api(`/hosts/${encodeURIComponent(selected)}/inventory`)
        .then((record) => !cancelled && setInventoryRecord(record))
        .catch(() => !cancelled && setInventoryRecord(null));
    };
    const fetchLogs = () => {
      api(`/logs?host_id=${encodeURIComponent(selected)}&limit=100`)
        .then((rows) => !cancelled && seedLogs(selected, rows))
        .catch(() => {});
    };
    fetchLogs();
    fetchInventory();
    const refresh = setInterval(() => {
      fetchLogs();
      fetchInventory();
    }, 60000);
    return () => {
      cancelled = true;
      clearInterval(refresh);
    };
  }, [selected, seedLogs]);

  const points = series[selected] || [];
  const last = latest[selected];
  const hostLogs = logLines[selected] || [];
  const inventory = inventoryRecord?.inventory;
  const lastT = points.length ? points[points.length - 1].t : null;
  const stale = !lastT || now - lastT > OFFLINE_MS;
  const chart = useMemo(() => points.map((p) => ({ ...p, time: clock(p.t) })), [points]);
  const spark = chart.slice(-60);
  const anomalies = anomaliesQ.data || [];
  const markers = useMemo(() => anomalyMarkers(anomalies, chart), [anomalies, chart]);
  const minuteBars = useMemo(() => perMinute(anomalies, Date.now()), [anomalies, version]); // eslint-disable-line react-hooks/exhaustive-deps

  const hostAlerts = active.filter((a) => a.host_id === selected);
  const otherAlerts = active.filter((a) => a.host_id !== selected);
  const warnings = hostAlerts.filter((a) => a.predicted);
  const openHere = hostAlerts.filter((a) => a.status === "open" && !a.predicted);

  let state = "ok";
  if (!host || stale) state = "off";
  else if (openHere.some((a) => a.severity === "HIGH")) state = "crit";
  else if (openHere.length) state = "warn";
  else if (warnings.length) state = "watch";

  const HERO = {
    ok: { icon: "🛡️", title: "All systems normal", sub: "Every reading is inside its normal range for this machine." },
    watch: { icon: "📈", title: "Trend warning", sub: warnings[0]?.explanation },
    warn: { icon: "⚠️", title: `${openHere.length} anomal${openHere.length > 1 ? "ies" : "y"} detected`, sub: openHere[0]?.explanation },
    crit: { icon: "🚨", title: "Critical anomaly", sub: openHere.find((a) => a.severity === "HIGH")?.explanation },
    off: {
      icon: "📴",
      title: host ? "No live data" : "Nothing monitored yet",
      sub: host ? `The agent on ${selected} has not sent anything for ${ago(host.last_seen)}. Start it again to see live graphs.`
        : "Add the computer you are using and its real CPU, memory, disk and network appear here within seconds.",
    },
  }[state];

  const pick = useCallback((id) => navigate(id ? `/live/${id}` : "/"), [navigate]);

  const act = async (id, action) => {
    try {
      await api(`/alerts/${id}/${action}`, { method: "POST" });
      toast.success(action === "ack" ? "Acknowledged" : "Resolved");
      bump();
    } catch (e) {
      toast.error(e.message);
    }
  };

  const learning = host && !host.baseline_ready;
  const learnPct = host ? Math.min(100, Math.round((host.baseline_samples / (host.baseline_target || 150)) * 100)) : 0;
  const procs = last?.top_processes || [];
  const maxProcCpu = Math.max(100, ...procs.map((p) => p.cpu));

  return (
    <div className="page">
      {/* machine switcher */}
      <div className="host-switch">
        {hosts.map((h) => (
          <button key={h.host_id} className={`host-pill ${h.host_id === selected ? "active" : ""}`} onClick={() => pick(h.host_id)}>
            <span className={`dot ${h.online ? "dot-on" : "dot-off"}`} />
            {h.host_id}
            {current?.matched && current.host_id === h.host_id && <span className="me">THIS DEVICE</span>}
          </button>
        ))}
        {isAdmin && !current?.matched && (
          <button className="host-pill" onClick={() => setShowAdd(true)}>＋ Monitor this device</button>
        )}
      </div>

      {/* status hero */}
      <section className={`hero hero-${state}`}>
        <div>
          <div className="hero-eyebrow">
            {isThisDevice ? "This device" : selected ? "Machine" : "Welcome"}
            {selected && <b style={{ color: "var(--text)" }}>{selected}</b>}
            {!stale && <span className="live-pill" style={{ padding: "1px 8px" }}><span className="dot dot-on" />live · {Math.max(0, Math.round((now - lastT) / 1000))}s ago</span>}
          </div>
          <div className="hero-title">{HERO.title}</div>
          <div className="hero-sub">{HERO.sub}</div>
          {host && (
            <div className="hero-meta">
              {host.hostname && <span>Host <b>{host.hostname}</b></span>}
              {host.os && <span>OS <b>{host.os}</b></span>}
              {host.cpu_count && <span>CPU <b>{host.cpu_count} cores</b></span>}
              {host.mem_total_gb && <span>RAM <b>{host.mem_total_gb} GB</b></span>}
              {host.boot_time && <span>Uptime <b>{uptime(host.boot_time)}</b></span>}
              {last?.process_count != null && <span>Processes <b>{last.process_count}</b></span>}
            </div>
          )}
          {learning && !stale && (
            <>
              <div className="hero-meta"><span>Learning this machine's normal behaviour: <b>{learnPct}%</b>. Rules and early warnings are already active.</span></div>
              <div className="learn-bar"><div className="learn-fill" style={{ width: `${learnPct}%` }} /></div>
            </>
          )}
          {!host && isAdmin && (
            <button className="btn btn-primary" style={{ marginTop: 14 }} onClick={() => setShowAdd(true)}>＋ Monitor this device</button>
          )}
        </div>
        <div className="hero-icon">{HERO.icon}</div>
      </section>

      {selected && (
        <div className="live-grid" style={{ marginTop: 16 }}>
          <div className="live-main">
            <div className="gauges">
              <Gauge label="CPU" value={last?.cpu} max={100} limit={limits.cpu ?? 90} spark={spark} sparkKey="cpu" />
              <Gauge label="Memory" value={last?.mem} max={100} limit={limits.mem ?? 90} spark={spark} sparkKey="mem" />
              <Gauge label="Disk" value={last?.disk} max={100} limit={limits.disk ?? 90} spark={spark} sparkKey="disk" />
              <Gauge label="Response" value={last?.resp_ms} unit=" ms" digits={0}
                     max={Math.max((limits.resp_ms ?? 2000) * 1.25, last?.resp_ms || 0)} limit={limits.resp_ms ?? 2000}
                     spark={spark} sparkKey="resp_ms" />
            </div>

            <section className="card chart-card">
              <div className="card-head">
                <h2>Live activity · red dots are detected anomalies</h2>
                <div className="legend-toggle">
                  {SERIES.map((s) => (
                    <button key={s.key} className={visible[s.key] ? "on" : ""} onClick={() => setVisible({ ...visible, [s.key]: !visible[s.key] })}>
                      <i style={{ background: s.color }} />{s.name}
                    </button>
                  ))}
                </div>
              </div>
              {chart.length < 2 ? <div className="empty">Waiting for live readings…</div> : (
                <ResponsiveContainer width="100%" height={320}>
                  <AreaChart data={chart} margin={{ top: 10, right: 10, left: -18, bottom: 0 }}>
                    <defs>
                      {SERIES.map((s) => (
                        <linearGradient key={s.key} id={`fill-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor={s.color} stopOpacity={0.18} />
                          <stop offset="100%" stopColor={s.color} stopOpacity={0} />
                        </linearGradient>
                      ))}
                    </defs>
                    <CartesianGrid stroke={GRID} vertical={false} />
                    <XAxis dataKey="time" stroke={AXIS} fontSize={11} minTickGap={50} tickLine={false} />
                    <YAxis domain={[0, 100]} stroke={AXIS} fontSize={11} unit="%" tickLine={false} axisLine={false} />
                    <Tooltip {...TOOLTIP} formatter={(v, n) => [`${Number(v).toFixed(1)}%`, n]} />
                    <ReferenceLine y={limits.cpu ?? 90} stroke="#dc2626" strokeDasharray="5 4"
                                   label={{ value: "limit", position: "insideTopRight", fill: "#dc2626", fontSize: 11 }} />
                    {SERIES.filter((s) => visible[s.key]).map((s) => (
                      <Area key={s.key} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2}
                            fill={`url(#fill-${s.key})`} isAnimationActive={false} dot={false} connectNulls />
                    ))}
                    {markers.map((m) => (
                      <ReferenceDot key={`${m.time}-${m.label}`} x={m.time} y={m.y} r={m.severity === "HIGH" ? 7 : 5}
                                    fill={SEV_COLOR[m.severity]} stroke="#ffffff" strokeWidth={2}
                                    label={m.severity === "HIGH" ? { value: m.label, position: "top", fill: "#dc2626", fontSize: 11 } : undefined} />
                    ))}
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </section>

            <section className="card chart-card">
              <div className="card-head"><h2>Anomalies detected per minute · last 30 min</h2>
                <span className="tiny muted">{anomalies.length} detections on this machine</span></div>
              <ResponsiveContainer width="100%" height={190}>
                <BarChart data={minuteBars} margin={{ top: 4, right: 8, left: -22, bottom: 0 }}>
                  <CartesianGrid stroke={GRID} vertical={false} />
                  <XAxis dataKey="time" stroke={AXIS} fontSize={10} minTickGap={30} tickLine={false} />
                  <YAxis allowDecimals={false} stroke={AXIS} fontSize={10} tickLine={false} axisLine={false} />
                  <Tooltip {...TOOLTIP} />
                  <Legend iconSize={9} wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="HIGH" stackId="a" fill={SEV_COLOR.HIGH} isAnimationActive={false} />
                  <Bar dataKey="MEDIUM" stackId="a" fill={SEV_COLOR.MEDIUM} isAnimationActive={false} />
                  <Bar dataKey="LOW" stackId="a" fill={SEV_COLOR.LOW} isAnimationActive={false} radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </section>
          </div>

          <aside className="live-side">
            <section className="card">
              <div className="card-head"><h2>Live alerts</h2>{hostAlerts.length > 0 && <SeverityBadge severity={hostAlerts[0].severity} />}</div>
              <div className="feed">
                {hostAlerts.length + otherAlerts.length === 0 && <div className="empty">No open alerts. Everything is normal.</div>}
                {[...hostAlerts, ...otherAlerts].slice(0, 12).map((a) => (
                  <div key={a.id} className={`feed-item f-${a.severity.toLowerCase()} ${a.status === "acknowledged" ? "f-ack" : ""}`}>
                    <div className="feed-top">
                      <span><SeverityBadge severity={a.severity} predicted={a.predicted} /> <b style={{ color: "var(--text)" }}>{a.host_id}</b> · {a.anomaly_type}</span>
                      <span>{ago(a.last_seen)}{a.repeat_count > 1 ? ` · ×${a.repeat_count}` : ""}</span>
                    </div>
                    <div className="feed-text">{a.explanation}</div>
                    {isAdmin && (
                      <div className="feed-actions">
                        {a.status === "open" && <button className="btn btn-small" onClick={() => act(a.id, "ack")}>Acknowledge</button>}
                        <button className="btn btn-small btn-primary" onClick={() => act(a.id, "resolve")}>Resolve</button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            <section className="card">
              <div className="card-head"><h2>Busiest processes</h2><span className="tiny muted">CPU % · live</span></div>
              {procs.length === 0 ? <div className="empty">Appears with the next reading.</div> : procs.map((p, i) => (
                <div key={`${p.name}-${i}`} className="proc-row">
                  <span className="proc-name" title={p.name}>{p.name}</span>
                  <div className="proc-bar"><div style={{ width: `${Math.min(100, (p.cpu / maxProcCpu) * 100)}%` }} /></div>
                  <span className="proc-val">{p.cpu.toFixed(1)}%</span>
                </div>
              ))}
            </section>

            <section className="card">
              <div className="card-head">
                <h2>System inventory</h2>
                <span className="tiny muted">
                  {inventoryRecord?.inventory_at ? `Updated ${ago(inventoryRecord.inventory_at)}` : "Waiting for inventory"}
                </span>
              </div>
              {!inventory ? <div className="empty">Inventory will appear with the agent's next update.</div> : (
                <>
                  <dl className="inventory-summary">
                    <dt>Operating system</dt><dd>{inventory.os || "Unavailable"}</dd>
                    <dt>Kernel · architecture</dt><dd>{[inventory.kernel, inventory.architecture].filter(Boolean).join(" · ") || "Unavailable"}</dd>
                    <dt>Processor</dt><dd>{inventory.cpu_model || "Unavailable"}</dd>
                    <dt>CPU cores</dt><dd>
                      {inventory.cores_physical != null || inventory.cores_logical != null
                        ? `${inventory.cores_physical ?? "?"} physical · ${inventory.cores_logical ?? "?"} logical`
                        : "Unavailable"}
                    </dd>
                    <dt>Memory</dt><dd>{inventory.ram_total_gb != null ? `${inventory.ram_total_gb} GB RAM` : "Unavailable"}
                      {inventory.swap_total_gb != null && ` · ${inventory.swap_total_gb} GB swap`}</dd>
                    <dt>Disks · interfaces</dt><dd>{(inventory.disks || []).length} · {(inventory.network || []).length}</dd>
                  </dl>
                  <details className="inventory-details">
                    <summary>Full machine details</summary>
                    <pre className="inventory-json">{JSON.stringify(inventory, null, 2)}</pre>
                  </details>
                </>
              )}
            </section>

            <section className="card">
              <div className="card-head">
                <h2>Live system logs</h2>
                <span className="tiny muted">{hostLogs.length} recent · newest first</span>
              </div>
              <div className="log-feed">
                {hostLogs.length === 0 ? <div className="empty">Waiting for real log lines from this machine.</div>
                  : hostLogs.slice(0, 100).map((line, index) => (
                    <div className="log-row" key={`${line.ts}-${line.source}-${index}`}>
                      <div className="log-meta">
                        <span className={`badge log-level-${(line.level || "info").toLowerCase()}`}>{line.level}</span>
                        <span className="log-source">{line.source}</span>
                        <time>{line.ts ? new Date(line.ts).toLocaleTimeString() : ""}</time>
                      </div>
                      <div className="log-message">{line.message}</div>
                    </div>
                  ))}
              </div>
            </section>

          </aside>
        </div>
      )}

      {showAdd && (
        <MonitorDevice
          onClose={() => setShowAdd(false)}
          onConnected={(id) => {
            setShowAdd(false);
            setCurrent({ host_id: id, matched: true });
            hostsQ.reload();
            pick(id);
          }}
        />
      )}
    </div>
  );
}
