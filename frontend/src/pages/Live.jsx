import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import toast from "react-hot-toast";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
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
  { key: "cpu", name: "CPU", color: "#4f8cff" },
  { key: "mem", name: "Memory", color: "#a78bfa" },
  { key: "disk", name: "Disk", color: "#22d3ee" },
];
const TOOLTIP = {
  contentStyle: { background: "#16213a", border: "1px solid #1f2b47", borderRadius: 8, color: "#e7ecf6", fontSize: 12 },
  labelStyle: { color: "#8b97b3" },
};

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
  const { series, latest, logins, seed, seedLogins, active, version, bump } = useLive();
  const now = useNow();
  const [current, setCurrent] = useState(null);       // what /hosts/current said
  const [showAdd, setShowAdd] = useState(false);
  const [visible, setVisible] = useState({ cpu: true, mem: true, disk: true });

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

  // History for the selected machine (the live stream then keeps it moving).
  useEffect(() => {
    if (!selected) return;
    api(`/metrics/${selected}?minutes=10`).then((rows) => seed(selected, rows)).catch(() => {});
  }, [selected, seed]);

  useEffect(() => {
    api("/auth-events?minutes=1440&limit=30").then(seedLogins).catch(() => {});
  }, [seedLogins]);

  const points = series[selected] || [];
  const last = latest[selected];
  const lastT = points.length ? points[points.length - 1].t : null;
  const stale = !lastT || now - lastT > OFFLINE_MS;
  const chart = useMemo(() => points.map((p) => ({ ...p, time: clock(p.t) })), [points]);
  const spark = chart.slice(-60);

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
  const learnPct = host ? Math.min(100, Math.round((host.baseline_samples / 300) * 100)) : 0;
  const procs = last?.top_processes || [];
  const maxProcCpu = Math.max(100, ...procs.map((p) => p.cpu));
  const hostLogins = logins.filter((l) => l.host_id === selected || l.host_id === "dashboard").slice(0, 8);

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
                <h2>Live system activity · last 10 min</h2>
                <div className="legend-toggle">
                  {SERIES.map((s) => (
                    <button key={s.key} className={visible[s.key] ? "on" : ""} onClick={() => setVisible({ ...visible, [s.key]: !visible[s.key] })}>
                      <i style={{ background: s.color }} />{s.name}
                    </button>
                  ))}
                </div>
              </div>
              {chart.length < 2 ? <div className="empty">Waiting for live readings…</div> : (
                <ResponsiveContainer width="100%" height={300}>
                  <AreaChart data={chart} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
                    <defs>
                      {SERIES.map((s) => (
                        <linearGradient key={s.key} id={`fill-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor={s.color} stopOpacity={0.35} />
                          <stop offset="100%" stopColor={s.color} stopOpacity={0} />
                        </linearGradient>
                      ))}
                    </defs>
                    <CartesianGrid stroke="#1a2542" vertical={false} />
                    <XAxis dataKey="time" stroke="#5d6987" fontSize={11} minTickGap={50} tickLine={false} />
                    <YAxis domain={[0, 100]} stroke="#5d6987" fontSize={11} unit="%" tickLine={false} axisLine={false} />
                    <Tooltip {...TOOLTIP} formatter={(v, n) => [`${Number(v).toFixed(1)}%`, n]} />
                    <ReferenceLine y={limits.cpu ?? 90} stroke="#ef4444" strokeDasharray="5 4"
                                   label={{ value: "limit", position: "insideTopRight", fill: "#ef4444", fontSize: 11 }} />
                    {SERIES.filter((s) => visible[s.key]).map((s) => (
                      <Area key={s.key} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2}
                            fill={`url(#fill-${s.key})`} isAnimationActive={false} dot={false} connectNulls />
                    ))}
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </section>

            <div className="grid-2" style={{ marginBottom: 0 }}>
              <section className="card chart-card">
                <div className="card-head"><h2>Network · KB/s</h2></div>
                <ResponsiveContainer width="100%" height={170}>
                  <AreaChart data={chart} margin={{ top: 4, right: 4, left: -18, bottom: 0 }}>
                    <CartesianGrid stroke="#1a2542" vertical={false} />
                    <XAxis dataKey="time" stroke="#5d6987" fontSize={10} minTickGap={60} tickLine={false} />
                    <YAxis stroke="#5d6987" fontSize={10} tickLine={false} axisLine={false} />
                    <Tooltip {...TOOLTIP} formatter={(v, n) => [`${Number(v).toFixed(1)} KB/s`, n]} />
                    <Area type="monotone" dataKey="net_in" name="In" stroke="#22c55e" fill="#22c55e22" strokeWidth={1.8} isAnimationActive={false} dot={false} />
                    <Area type="monotone" dataKey="net_out" name="Out" stroke="#f59e0b" fill="#f59e0b22" strokeWidth={1.8} isAnimationActive={false} dot={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </section>
              <section className="card chart-card">
                <div className="card-head"><h2>Error log lines · per minute</h2></div>
                <ResponsiveContainer width="100%" height={170}>
                  <BarChart data={chart.slice(-90)} margin={{ top: 4, right: 4, left: -18, bottom: 0 }}>
                    <CartesianGrid stroke="#1a2542" vertical={false} />
                    <XAxis dataKey="time" stroke="#5d6987" fontSize={10} minTickGap={60} tickLine={false} />
                    <YAxis allowDecimals={false} stroke="#5d6987" fontSize={10} tickLine={false} axisLine={false} />
                    <Tooltip {...TOOLTIP} />
                    <ReferenceLine y={limits.error_count ?? 20} stroke="#ef4444" strokeDasharray="5 4" />
                    <Bar dataKey="error_count" name="Errors/min" fill="#ef4444" isAnimationActive={false} radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </section>
            </div>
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
              <div className="card-head"><h2>Recent logins</h2></div>
              {hostLogins.length === 0 ? <div className="empty">No login attempts yet.</div> : hostLogins.map((l) => (
                <div key={l.id} className="login-row">
                  <span>{l.success ? <span className="text-ok">✔</span> : <span className="text-high">✖</span>} {l.username}</span>
                  <span className="muted">{l.source_ip} · {l.host_id === "dashboard" ? "dashboard" : l.source} · {ago(l.ts)}</span>
                </div>
              ))}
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
