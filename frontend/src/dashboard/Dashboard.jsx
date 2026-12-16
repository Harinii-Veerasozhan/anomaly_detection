import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, wsUrl } from "../api.js";
import { Donut, LiveChart, Ring, Sparkline } from "./charts.jsx";
import "./dashboard.css";

// ============================================================
//  One-page live dashboard for the monitored system.
//  Everything is real: readings arrive every 2 s over WebSocket.
// ============================================================

const WINDOW_MS = 5 * 60 * 1000;
const KEEP_MS = 15 * 60 * 1000;
const MAX_LOGS = 300;
const SEV = { HIGH: "#dc2626", MEDIUM: "#d97706", LOW: "#ca8a04" };
const FLOOR = { cpu: 3, mem: 1.5, resp_ms: 30, error_count: 1 };

const safe = (p, fallback) => p.catch(() => fallback);
const ago = (ts) => {
  if (!ts) return "never";
  const s = Math.max(0, Math.round((Date.now() - new Date(ts).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
};
const hhmmss = (ts) => new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const initials = (name = "?") => name.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((s) => s[0].toUpperCase()).join("");
const avatarColor = (name = "") => ["#2563eb", "#7c3aed", "#0891b2", "#16a34a", "#d97706", "#db2777"][[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % 6];

function toPoint(m) {
  return {
    t: new Date(m.ts).getTime(), cpu: m.cpu, mem: m.mem, disk: m.disk,
    net: (m.net_in || 0) + (m.net_out || 0), net_in: m.net_in, net_out: m.net_out,
    resp_ms: m.resp_ms, error_count: m.error_count,
  };
}

/** Anomaly score: how far the newest reading is from this machine's recent normal (in standard deviations). */
export function withScores(points) {
  const out = [];
  for (let i = 0; i < points.length; i += 1) {
    const hist = points.slice(Math.max(0, i - 150), i);
    let score = 0;
    if (hist.length >= 10) {
      for (const k of Object.keys(FLOOR)) {
        const vals = hist.map((p) => p[k] || 0);
        const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
        const std = Math.sqrt(vals.reduce((a, b) => a + (b - mean) ** 2, 0) / vals.length);
        score = Math.max(score, Math.abs((points[i][k] || 0) - mean) / Math.max(std, FLOOR[k]));
      }
    }
    out.push({ ...points[i], score: Math.min(10, score) });
  }
  return out;
}

function levelClass(level = "") {
  const l = level.toUpperCase();
  if (l === "ERROR" || l === "CRITICAL" || l === "FATAL") return "err";
  if (l.startsWith("WARN")) return "warn";
  return "info";
}

export default function Dashboard() {
  const [system, setSystem] = useState(null);
  const [points, setPoints] = useState([]);
  const [latest, setLatest] = useState(null);
  const [anomalies, setAnomalies] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [logs, setLogs] = useState([]);
  const [logArrivals, setLogArrivals] = useState([]);
  const [users, setUsers] = useState([]);
  const [auth, setAuth] = useState([]);
  const [limits, setLimits] = useState({ cpu: 90, mem: 90, disk: 90, resp_ms: 2000 });
  const [today, setToday] = useState(0);
  const [connected, setConnected] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [logFilter, setLogFilter] = useState("all");
  const [logSearch, setLogSearch] = useState("");
  const [paused, setPaused] = useState(false);
  const [buffered, setBuffered] = useState(0);
  const pausedRef = useRef(false);
  const pending = useRef([]);
  const hostRef = useRef(null);

  // ---------- initial load ----------
  const loadAlerts = useCallback(async () => {
    const host = hostRef.current;
    const [al, an, ov] = await Promise.all([
      safe(api("/alerts?status=active&limit=200"), []),
      host ? safe(api(`/anomalies?host_id=${host}&limit=500`), []) : Promise.resolve([]),
      safe(api("/overview"), null),
    ]);
    setAlerts(al);
    setAnomalies(an);
    if (ov) setToday(ov.anomalies_today || 0);
  }, []);

  useEffect(() => {
    (async () => {
      let sys = await safe(api("/system"), null);
      if (!sys || !sys.host_id) {
        const hosts = await safe(api("/hosts"), []);
        sys = hosts.filter((h) => h.host_id !== "dashboard").sort((a, b) => new Date(b.last_seen || 0) - new Date(a.last_seen || 0))[0] || null;
      }
      setSystem(sys);
      hostRef.current = sys?.host_id || null;
      const [settings, rows, lg, us, ae] = await Promise.all([
        safe(api("/settings"), []),
        sys ? safe(api(`/metrics/${sys.host_id}?minutes=15`), []) : Promise.resolve([]),
        safe(api("/logs?limit=150"), []),
        safe(api("/users/online"), []),
        safe(api("/auth-events?minutes=1440&limit=10"), []),
      ]);
      setLimits((l) => ({ ...l, ...Object.fromEntries(settings.map((s) => [s.name, s.value])) }));
      setPoints(rows.map(toPoint));
      if (rows.length) setLatest(rows[rows.length - 1]);
      setLogs(lg.map((r, i) => ({ ...r, _id: `s${i}` })));
      setUsers(us);
      setAuth(ae);
      loadAlerts();
    })();
  }, [loadAlerts]);

  // refresh slow-changing panels
  useEffect(() => {
    const a = setInterval(() => setNow(Date.now()), 1000);
    const b = setInterval(async () => {
      setUsers(await safe(api("/users/online"), []));
      const sys = await safe(api("/system"), null);
      if (sys && sys.host_id) setSystem(sys);
    }, 15000);
    const c = setInterval(loadAlerts, 20000);
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); };
  }, [loadAlerts]);

  // ---------- live stream ----------
  useEffect(() => {
    let ws;
    let stop = false;
    let retry;
    const connect = () => {
      ws = new WebSocket(wsUrl());
      ws.onopen = () => setConnected(true);
      ws.onclose = () => { setConnected(false); if (!stop) retry = setTimeout(connect, 3000); };
      ws.onerror = () => ws.close();
      ws.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch { return; }
        if (msg.type === "metric") {
          if (!hostRef.current) { hostRef.current = msg.host_id; setSystem((s) => s || { host_id: msg.host_id }); }
          if (msg.host_id !== hostRef.current) return;
          const p = toPoint(msg.data);
          setPoints((ps) => [...ps.filter((x) => x.t > p.t - KEEP_MS), p]);
          setLatest(msg.data);
        } else if (msg.type === "logs") {
          const lines = (msg.lines || []).map((l, i) => ({ ...l, host_id: msg.host_id, _id: `${Date.now()}-${i}-${Math.random()}`, _new: true }));
          setLogArrivals((a) => [...a.filter((t) => t > Date.now() - 60000), ...lines.map(() => Date.now())]);
          if (pausedRef.current) {
            pending.current = [...lines.reverse(), ...pending.current].slice(0, MAX_LOGS);
            setBuffered(pending.current.length);
          } else {
            setLogs((ls) => [...lines.reverse(), ...ls].slice(0, MAX_LOGS));
          }
        } else if (msg.type === "auth") {
          setAuth((a) => [{ ...msg.data, id: `${msg.data.ts}-${Math.random()}` }, ...a].slice(0, 10));
        } else if (msg.type === "alert") {
          loadAlerts();
        }
      };
    };
    connect();
    return () => { stop = true; clearTimeout(retry); if (ws) ws.close(); };
  }, [loadAlerts]);

  const pause = (v) => {
    pausedRef.current = v;
    setPaused(v);
    if (!v && pending.current.length) {
      setLogs((ls) => [...pending.current, ...ls].slice(0, MAX_LOGS));
      pending.current = [];
      setBuffered(0);
    }
  };

  // ---------- derived ----------
  const scored = useMemo(() => withScores(points), [points]);
  const recent = points.filter((p) => p.t > now - 120000);
  const lastT = points.length ? points[points.length - 1].t : 0;
  const live = connected && now - lastT < 15000;
  const inv = system?.inventory || {};
  const hostAlerts = alerts.filter((a) => !system || a.host_id === system.host_id || a.host_id === "dashboard");
  const open = hostAlerts.filter((a) => a.status === "open");
  const counts = { HIGH: 0, MEDIUM: 0, LOW: 0 };
  hostAlerts.forEach((a) => { counts[a.severity] += 1; });
  const logsPerMin = logArrivals.filter((t) => t > now - 60000).length;

  const health = Math.max(0, Math.round(
    100 - counts.HIGH * 25 - counts.MEDIUM * 10 - counts.LOW * 3
    - Math.max(0, (latest?.cpu || 0) - 80) - Math.max(0, (latest?.mem || 0) - 85) - Math.max(0, (latest?.disk || 0) - 85),
  ));
  const status = !live ? { text: "NO DATA", cls: "off", color: "#94a3b8" }
    : open.some((a) => a.severity === "HIGH") ? { text: "CRITICAL", cls: "crit", color: "#dc2626" }
      : open.length ? { text: "WARNING", cls: "warn", color: "#d97706" }
        : { text: "HEALTHY", cls: "ok", color: "#16a34a" };

  const markers = useMemo(() => {
    const out = [];
    const seen = new Set();
    for (const a of anomalies) {
      const t = new Date(a.ts).getTime();
      if (t < now - WINDOW_MS) continue;
      let best = null;
      for (const p of points) if (!best || Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
      if (!best || seen.has(best.t)) continue;
      seen.add(best.t);
      const key = ["cpu", "mem", "disk"].includes(a.top_feature) ? a.top_feature : "cpu";
      out.push({ t: best.t, y: best[key], severity: a.severity, label: a.severity === "HIGH" ? a.anomaly_type : "" });
    }
    return out;
  }, [anomalies, points, now]);
  const scoreMarkers = markers.map((m) => ({ ...m, y: (scored.find((p) => p.t === m.t) || {}).score || 0, label: "" }));

  const shownLogs = logs.filter((l) => (logFilter === "all" || levelClass(l.level) === logFilter)
    && (!logSearch || `${l.source} ${l.message}`.toLowerCase().includes(logSearch.toLowerCase())));
  const errCount = logs.filter((l) => levelClass(l.level) === "err").length;
  const warnCount = logs.filter((l) => levelClass(l.level) === "warn").length;

  const resolve = async (id) => {
    try { await api(`/alerts/${id}/resolve`, { method: "POST" }); loadAlerts(); } catch { /* ignore */ }
  };

  const KPI = [
    { k: "cpu", label: "CPU", value: latest?.cpu, unit: "%", limit: limits.cpu, color: "#2563eb" },
    { k: "mem", label: "Memory", value: latest?.mem, unit: "%", limit: limits.mem, color: "#7c3aed" },
    { k: "disk", label: "Disk", value: latest?.disk, unit: "%", limit: limits.disk, color: "#0891b2" },
    { k: "net", label: "Network", value: latest ? (latest.net_in || 0) + (latest.net_out || 0) : null, unit: "KB/s", color: "#16a34a" },
    { k: "logs", label: "Log lines / min", value: logsPerMin, unit: "", color: "#475569", spark: false },
    { k: "anom", label: "Anomalies today", value: today, unit: "", color: today ? "#dc2626" : "#16a34a", spark: false, alarm: today > 0 },
  ];

  if (!system && !points.length) {
    return (
      <div className="db">
        <div className="db-card db-empty">
          <h2>Waiting for the monitoring agent…</h2>
          <p>Start everything with <code>bash run.sh</code>. The agent on this machine starts automatically and its live data appears here within seconds.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="db">
      {/* ===== Header ===== */}
      <section className={`db-card db-head db-${status.cls}`}>
        <div className="db-head-main">
          <div className="db-eyebrow">
            <span className={`db-live ${live ? "on" : ""}`} />{live ? `LIVE · updated ${Math.max(0, Math.round((now - lastT) / 1000))}s ago` : "WAITING FOR DATA"}
          </div>
          <h1 className="db-title">{inv.hostname || system?.hostname || system?.host_id || "This system"}</h1>
          <div className="db-specs">
            {(inv.os || system?.os) && <span>{inv.os || system?.os}</span>}
            {inv.cpu_model && <span>{inv.cpu_model}</span>}
            {(inv.cores_logical || system?.cpu_count) && <span>{inv.cores_logical || system?.cpu_count} cores</span>}
            {(inv.ram_total_gb || system?.mem_total_gb) && <span>{inv.ram_total_gb || system?.mem_total_gb} GB RAM</span>}
            {latest?.process_count != null && <span>{latest.process_count} processes</span>}
          </div>
          {system && system.baseline_ready === false && (
            <div className="db-learn">Learning normal behaviour · {Math.min(100, Math.round(((system.baseline_samples || 0) / (system.baseline_target || 150)) * 100))}%
              <div><i style={{ width: `${Math.min(100, Math.round(((system.baseline_samples || 0) / (system.baseline_target || 150)) * 100))}%` }} /></div>
            </div>
          )}
        </div>
        <div className="db-head-side">
          <div className={`db-status db-status-${status.cls}`}>{status.text}</div>
          <Ring value={live ? health : 0} color={status.color} label="health" />
        </div>
      </section>

      {/* ===== KPI tiles ===== */}
      <section className="db-kpis">
        {KPI.map((k) => {
          const over = k.limit != null && k.value != null && k.value > k.limit;
          return (
            <div key={k.k} className={`db-card db-kpi ${over || k.alarm ? "alarm" : ""}`}>
              <div className="db-kpi-label">{k.label}</div>
              <div className="db-kpi-value" style={{ color: over || k.alarm ? "#dc2626" : "#0f172a" }}>
                {k.value == null ? "–" : k.unit === "%" ? Number(k.value).toFixed(1) : Math.round(k.value)}
                <small>{k.unit}</small>
              </div>
              {k.spark === false
                ? <div className="db-kpi-note">{k.k === "logs" ? `${errCount} errors · ${warnCount} warnings shown` : `${open.length} open alert${open.length === 1 ? "" : "s"}`}</div>
                : <Sparkline values={recent.map((p) => p[k.k])} color={over ? "#dc2626" : k.color} />}
            </div>
          );
        })}
      </section>

      {/* ===== Main live chart + anomalies ===== */}
      <section className="db-row db-row-main">
        <div className="db-card">
          <div className="db-card-head">
            <h2>Real-time performance</h2>
            <div className="db-legend">
              <span><i style={{ background: "#2563eb" }} />CPU {latest?.cpu != null ? `${latest.cpu.toFixed(0)}%` : ""}</span>
              <span><i style={{ background: "#7c3aed" }} />Memory {latest?.mem != null ? `${latest.mem.toFixed(0)}%` : ""}</span>
              <span><i style={{ background: "#0891b2" }} />Disk {latest?.disk != null ? `${latest.disk.toFixed(0)}%` : ""}</span>
              <span><i className="dot-red" />Anomaly</span>
            </div>
          </div>
          <LiveChart data={points} now={now} windowMs={WINDOW_MS} height={390} threshold={limits.cpu} markers={markers}
                     series={[{ key: "cpu", label: "CPU", color: "#2563eb" }, { key: "mem", label: "Memory", color: "#7c3aed" },
                       { key: "disk", label: "Disk", color: "#0891b2", area: false }]} />
        </div>
        <div className="db-card db-anom">
          <div className="db-card-head"><h2>Open alerts</h2></div>
          <div className="db-donut">
            <Donut parts={[{ label: "HIGH", value: counts.HIGH, color: SEV.HIGH }, { label: "MEDIUM", value: counts.MEDIUM, color: SEV.MEDIUM }, { label: "LOW", value: counts.LOW, color: SEV.LOW }]}
                   center={hostAlerts.length} sub="active" />
            <div className="db-donut-legend">
              {Object.entries(counts).map(([s, n]) => <div key={s}><i style={{ background: SEV[s] }} />{s}<b>{n}</b></div>)}
            </div>
          </div>
          <div className="db-alert-list">
            {hostAlerts.length === 0 && <div className="db-muted">No active alerts. Everything is normal.</div>}
            {hostAlerts.slice(0, 5).map((a) => (
              <div key={a.id} className={`db-alert sev-${a.severity.toLowerCase()}`}>
                <div className="db-alert-top"><b>{a.severity}</b> {a.anomaly_type}<span>{ago(a.last_seen)}</span></div>
                <div className="db-alert-text">{a.explanation}</div>
                <button onClick={() => resolve(a.id)}>Resolve</button>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ===== Anomaly score + network ===== */}
      <section className="db-row db-row-half">
        <div className="db-card">
          <div className="db-card-head"><h2>Anomaly score</h2><span className="db-muted">how far from normal · peaks = anomalies</span></div>
          <LiveChart data={scored} now={now} windowMs={WINDOW_MS} height={210} yMax={10} yUnit="" threshold={3}
                     thresholdLabel="anomaly threshold" dangerAbove={3} markers={scoreMarkers}
                     series={[{ key: "score", label: "Score", color: "#2563eb" }]} />
        </div>
        <div className="db-card">
          <div className="db-card-head"><h2>Network traffic</h2><span className="db-muted">KB/s</span></div>
          <LiveChart data={points} now={now} windowMs={WINDOW_MS} height={210} yMax="auto" yUnit=""
                     series={[{ key: "net_in", label: "In", color: "#16a34a" }, { key: "net_out", label: "Out", color: "#d97706" }]} />
        </div>
      </section>

      {/* ===== Live logs ===== */}
      <section className="db-card db-logs" onMouseEnter={() => pause(true)} onMouseLeave={() => pause(false)}>
        <div className="db-card-head">
          <h2>Live logs <span className="db-rate">{logsPerMin} lines/min</span></h2>
          <div className="db-log-tools">
            {[["all", `All ${logs.length}`], ["err", `Errors ${errCount}`], ["warn", `Warnings ${warnCount}`]].map(([v, t]) => (
              <button key={v} className={logFilter === v ? "on" : ""} onClick={() => setLogFilter(v)}>{t}</button>
            ))}
            <input placeholder="Search logs" value={logSearch} onChange={(e) => setLogSearch(e.target.value)} />
            <span className={`db-pause ${paused ? "on" : ""}`}>{paused ? `Paused${buffered ? ` · ${buffered} new` : ""}` : "Streaming"}</span>
          </div>
        </div>
        <div className="db-log-table">
          <table>
            <thead><tr><th style={{ width: 92 }}>Time</th><th style={{ width: 170 }}>Source</th><th style={{ width: 92 }}>Level</th><th>Message</th></tr></thead>
            <tbody>
              {shownLogs.length === 0 && <tr><td colSpan={4} className="db-muted">No log lines yet. They appear here as the system writes them.</td></tr>}
              {shownLogs.map((l) => (
                <tr key={l._id} className={`lv-${levelClass(l.level)} ${l._new ? "fresh" : ""}`}>
                  <td className="mono">{hhmmss(l.ts)}</td>
                  <td className="src" title={l.source}>{l.source}</td>
                  <td><span className={`lvl lvl-${levelClass(l.level)}`}>{(l.level || "INFO").toUpperCase()}</span></td>
                  <td className="msg" title={l.message}>{l.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ===== People + processes ===== */}
      <section className="db-row db-row-three">
        <div className="db-card">
          <div className="db-card-head"><h2>Who is logged in</h2><span className="db-muted">dashboard</span></div>
          {users.length === 0 && <div className="db-muted">Nobody online.</div>}
          {users.slice(0, 6).map((u) => (
            <div key={u.email} className="db-person">
              <span className="db-avatar" style={{ background: avatarColor(u.name) }}>{initials(u.name)}</span>
              <div className="db-person-main"><b>{u.name}</b><span>{u.email}</span></div>
              {u.online ? <span className="db-online">Online</span> : <span className="db-muted">{ago(u.last_seen)}</span>}
            </div>
          ))}
          {(inv.logged_in_users || []).length > 0 && <div className="db-sub">On this machine</div>}
          {(inv.logged_in_users || []).slice(0, 4).map((u, i) => (
            <div key={`${u.name}-${i}`} className="db-person">
              <span className="db-avatar" style={{ background: avatarColor(u.name) }}>{initials(u.name)}</span>
              <div className="db-person-main"><b>{u.name}</b><span>{u.terminal || ""} {u.host ? `from ${u.host}` : ""}</span></div>
              <span className="db-online">Session</span>
            </div>
          ))}
        </div>
        <div className="db-card">
          <div className="db-card-head"><h2>Login attempts</h2><span className="db-muted">live</span></div>
          {auth.length === 0 && <div className="db-muted">No login attempts yet.</div>}
          {auth.slice(0, 8).map((e, i) => (
            <div key={e.id || i} className="db-login">
              <span className={e.success ? "ok" : "bad"}>{e.success ? "Success" : "Failed"}</span>
              <b>{e.username}</b><span className="db-muted">{e.source_ip} · {ago(e.ts)}</span>
            </div>
          ))}
        </div>
        <div className="db-card">
          <div className="db-card-head"><h2>Top processes</h2><span className="db-muted">CPU %</span></div>
          {!(latest?.top_processes || []).length && <div className="db-muted">Appears with the next reading.</div>}
          {(latest?.top_processes || []).map((p, i) => (
            <div key={`${p.name}-${i}`} className="db-proc">
              <span title={p.name}>{p.name}</span>
              <div><i style={{ width: `${Math.min(100, p.cpu)}%`, background: p.cpu > 80 ? "#dc2626" : "#2563eb" }} /></div>
              <b>{p.cpu.toFixed(1)}%</b>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
