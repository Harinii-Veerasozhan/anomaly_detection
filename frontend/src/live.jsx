import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import toast from "react-hot-toast";
import { api, wsUrl } from "./api.js";

// Live alerts over WebSocket: pop-ups, beep, bell count, tab title and browser notifications.
const LiveContext = createContext({ version: 0, active: [], connected: false });
const RANK = { LOW: 1, MEDIUM: 2, HIGH: 3 };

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

export function LiveProvider({ children }) {
  const [version, setVersion] = useState(0);
  const [active, setActive] = useState([]);
  const [connected, setConnected] = useState(false);
  const wsRef = useRef(null);

  // Load the list of unresolved alerts (for the bell and the red bar).
  useEffect(() => {
    let cancelled = false;
    api("/alerts?status=active&limit=500")
      .then((rows) => !cancelled && setActive(rows))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [version]);

  // Tab title shows the number of open alerts.
  useEffect(() => {
    const open = active.filter((a) => a.status === "open").length;
    document.title = open ? `(${open}) Anomaly Monitor` : "Anomaly Monitor";
  }, [active]);

  // WebSocket with automatic reconnect.
  useEffect(() => {
    let stopped = false;
    let retry = null;
    let ping = null;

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
        if (msg.type !== "alert") return;
        const a = msg.alert;
        const isNew = msg.op === "INSERT";
        const upgraded = msg.old_severity && RANK[a.severity] > RANK[msg.old_severity];
        if ((isNew || upgraded) && a.status !== "resolved") {
          const text = `${upgraded ? "Now " : ""}${a.severity} on ${a.host_id}: ${a.explanation}`;
          const style = { maxWidth: 480 };
          if (a.severity === "HIGH") toast.error(text, { duration: 10000, style });
          else if (a.severity === "MEDIUM") toast(text, { icon: "⚠️", duration: 7000, style });
          else toast(text, { icon: "📈", duration: 6000, style });
          if (a.severity !== "LOW") beep(a.severity);
          notifyBrowser(a);
        }
        setVersion((v) => v + 1);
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

  return <LiveContext.Provider value={{ version, active, connected, bump }}>{children}</LiveContext.Provider>;
}

export function useLive() {
  return useContext(LiveContext);
}
