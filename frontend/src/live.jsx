import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import toast from "react-hot-toast";
import { api, wsUrl } from "./api.js";

// Everything live comes through one WebSocket:
//   "metric" -> a real reading from an agent (every 2 s per machine)
//   "auth"   -> a real login attempt
//   "alert"  -> a new or changed alert from the detector
export const LiveContext = createContext(null);
const RANK = { LOW: 1, MEDIUM: 2, HIGH: 3 };
const WINDOW_MS = 10 * 60 * 1000; // keep the last 10 minutes per machine in memory

function beep(severity) {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx();
    const tones = severity === "HIGH" ? [880, 660, 880] : [660];
    tones.forEach((f, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = f;
      gain.gain.value = 0.15;
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + i * 0.2);
      osc.stop(ctx.currentTime + i * 0.2 + 0.15);
    });
    setTimeout(() => ctx.close(), 1000);
  } catch {
    /* audio not available */
  }
}

function notifyBrowser(alert) {
  if (!("Notification" in window) || Notification.permission !== "granted" || !document.hidden) return;
  try {
    new Notification(`${alert.severity} alert on ${alert.host_id}`, { body: alert.explanation, tag: `alert-${alert.id}` });
  } catch {
    /* ignore */
  }
}

export function toPoint(m) {
  return {
    t: new Date(m.ts).getTime(),
    cpu: m.cpu, mem: m.mem, disk: m.disk,
    net_in: m.net_in, net_out: m.net_out,
    resp_ms: m.resp_ms, error_count: m.error_count,
    disk_read_kbps: m.disk_read_kbps, disk_write_kbps: m.disk_write_kbps,
    temp_c: m.temp_c, battery_percent: m.battery_percent, cpu_per_core: m.cpu_per_core,
  };
}

function trim(points, now) {
  const cutoff = now - WINDOW_MS;
  let i = 0;
  while (i < points.length && points[i].t < cutoff) i += 1;
  return i ? points.slice(i) : points;
}

function mergeLogs(existing, incoming) {
  const merged = new Map();
  for (const line of [...incoming, ...existing]) {
    const key = `${line.ts}|${line.source}|${line.level}|${line.message}`;
    if (!merged.has(key)) merged.set(key, line);
  }
  return [...merged.values()]
    .sort((a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime())
    .slice(0, 500);
}

function mergeLogins(existing, incoming) {
  const merged = new Map();
  for (const login of [...incoming, ...existing]) {
    const key = `${login.host_id || ""}|${login.ts || ""}|${login.username || ""}|${login.source_ip || ""}|${login.success}`;
    if (!merged.has(key)) merged.set(key, login);
  }
  return [...merged.values()]
    .sort((a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime())
    .slice(0, 50);
}

export function LiveProvider({ children }) {
  const [version, setVersion] = useState(0);
  const [active, setActive] = useState([]);
  const [connected, setConnected] = useState(false);
  const [series, setSeries] = useState({});   // host -> [{t, cpu, mem, ...}]
  const [latest, setLatest] = useState({});   // host -> last reading (incl. top_processes)
  const [logins, setLogins] = useState([]);   // most recent login attempts, newest first
  const [logLines, setLogLines] = useState({}); // host -> newest real log lines
  const [logBatches, setLogBatches] = useState([]); // incoming line counts for live rate charts
  const wsRef = useRef(null);
  const logBatchId = useRef(0);

  // Unresolved alerts (bell, red bar, alert feed). Reloaded whenever an alert changes.
  useEffect(() => {
    let cancelled = false;
    api("/alerts?status=active&limit=500")
      .then((rows) => !cancelled && setActive(rows))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [version]);

  useEffect(() => {
    const open = active.filter((a) => a.status === "open").length;
    document.title = open ? `(${open}) Anomaly Monitor` : "Anomaly Monitor";
  }, [active]);

  // Fill a machine's history from the database (used when the page opens).
  const seed = useCallback((hostId, rows) => {
    const pts = rows.map(toPoint);
    setSeries((s) => {
      const existing = s[hostId] || [];
      const lastSeeded = pts.length ? pts[pts.length - 1].t : 0;
      const merged = [...pts, ...existing.filter((p) => p.t > lastSeeded)];
      return { ...s, [hostId]: trim(merged, Date.now()) };
    });
    if (rows.length) {
      setLatest((l) => (l[hostId] ? l : { ...l, [hostId]: rows[rows.length - 1] }));
    }
  }, []);

  const seedLogins = useCallback((rows) => setLogins((existing) => mergeLogins(existing, rows)), []);
  const seedLogs = useCallback((hostId, rows) => {
    setLogLines((current) => ({
      ...current,
      [hostId]: mergeLogs(current[hostId] || [], rows),
    }));
  }, []);

  useEffect(() => {
    let stopped = false;
    let retry = null;
    let ping = null;

    const onAlert = (msg) => {
      const a = msg.alert;
      const isNew = msg.op === "INSERT";
      const upgraded = msg.old_severity && RANK[a.severity] > RANK[msg.old_severity];
      if ((isNew || upgraded) && a.status !== "resolved") {
        const text = `${upgraded ? "Now " : ""}${a.severity} on ${a.host_id}: ${a.explanation}`;
        const style = { maxWidth: 480 };
        if (a.severity === "HIGH") toast.error(text, { duration: 10000, style });
        else if (a.severity === "MEDIUM") toast(text, { duration: 7000, style });
        else toast(text, { duration: 6000, style });
        if (a.severity !== "LOW") beep(a.severity);
        notifyBrowser(a);
      }
      setVersion((v) => v + 1);
    };

    const onMetric = (msg) => {
      const now = Date.now();
      const p = toPoint(msg.data);
      setSeries((s) => ({ ...s, [msg.host_id]: trim([...(s[msg.host_id] || []), p], now) }));
      setLatest((l) => ({ ...l, [msg.host_id]: msg.data }));
    };

    const onAuth = (msg) => {
      const login = { ...msg.data, host_id: msg.host_id, id: `${msg.data.ts}-${msg.host_id}` };
      setLogins((rows) => mergeLogins(rows, [login]));
    };

    const onLogs = (msg) => {
      const lines = msg.lines || [];
      setLogLines((current) => ({
        ...current,
        [msg.host_id]: mergeLogs(current[msg.host_id] || [], [...lines].reverse()),
      }));
      if (lines.length) {
        const receivedAt = Date.now();
        setLogBatches((batches) => [
          ...batches.filter((batch) => batch.t >= receivedAt - 5 * 60 * 1000),
          { id: ++logBatchId.current, t: receivedAt, host_id: msg.host_id, count: lines.length },
        ].slice(-1000));
      }
    };

    const connect = () => {
      const ws = new WebSocket(wsUrl());
      wsRef.current = ws;
      ws.onopen = () => {
        setConnected(true);
        ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
      };
      ws.onmessage = (ev) => {
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (msg.type === "alert") onAlert(msg);
        else if (msg.type === "metric") onMetric(msg);
        else if (msg.type === "auth") onAuth(msg);
        else if (msg.type === "logs") onLogs(msg);
      };
      ws.onclose = (ev) => {
        setConnected(false);
        clearInterval(ping);
        if (!stopped && ev.code !== 4401) retry = setTimeout(connect, 3000);
      };
      ws.onerror = () => ws.close();
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearInterval(ping);
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  const bump = () => setVersion((v) => v + 1);

  return (
    <LiveContext.Provider value={{
      version, active, connected, bump, series, latest, logins, logLines, logBatches, seed, seedLogins, seedLogs,
    }}>
      {children}
    </LiveContext.Provider>
  );
}

export function useLive() {
  return useContext(LiveContext);
}
