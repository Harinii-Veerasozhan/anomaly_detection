import React from "react";
import { Area, AreaChart, ResponsiveContainer, YAxis } from "recharts";

const COLORS = { ok: "#16a34a", warn: "#d97706", high: "#dc2626", idle: "#94a3b8" };

export function levelOf(value, limit) {
  if (value == null || Number.isNaN(value)) return "idle";
  if (value > limit) return "high";
  if (value > limit * 0.8) return "warn";
  return "ok";
}

// Point on a circle; angle 0 = straight up, clockwise.
function polar(cx, cy, r, deg) {
  const rad = ((deg - 90) * Math.PI) / 180;
  return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
}

function arc(cx, cy, r, start, end) {
  const [x1, y1] = polar(cx, cy, r, start);
  const [x2, y2] = polar(cx, cy, r, end);
  const large = end - start > 180 ? 1 : 0;
  return `M ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2}`;
}

/** A 240-degree radial gauge with a live sparkline underneath. */
export default function Gauge({ label, value, max, limit, unit = "%", digits = 1, spark = [], sparkKey }) {
  const level = limit == null ? (value == null ? "idle" : "ok") : levelOf(value, limit);
  const color = COLORS[level];
  const START = -120;
  const SWEEP = 240;
  const v = value == null ? 0 : Math.max(0, Math.min(value, max));
  const end = START + (SWEEP * v) / max;
  const limitAngle = limit == null ? null : START + (SWEEP * Math.min(limit, max)) / max;
  const [lx1, ly1] = limitAngle == null ? [] : polar(100, 100, 66, limitAngle);
  const [lx2, ly2] = limitAngle == null ? [] : polar(100, 100, 92, limitAngle);
  const gid = `g-${label.replace(/\W/g, "")}`;
  const shown = value == null ? "–" : Number(value).toFixed(digits);

  return (
    <div className={`gauge-card ${level === "high" ? "g-high" : level === "warn" ? "g-warn" : ""}`}>
      <div className="gauge-head">
        <span className="gauge-label">{label}</span>
        {limit != null && <span className="gauge-limit">limit {limit}{unit.trim()}</span>}
      </div>
      <svg viewBox="0 0 200 165" className="gauge-svg" role="img" aria-label={`${label} ${shown}${unit}`}>
        <defs>
          <linearGradient id={gid} x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor={color} stopOpacity="0.55" />
            <stop offset="100%" stopColor={color} stopOpacity="1" />
          </linearGradient>
        </defs>
        <path d={arc(100, 100, 80, START, START + SWEEP)} stroke="#eef2f7" strokeWidth="14" fill="none" strokeLinecap="round" />
        {value != null && v > 0 && (
          <path d={arc(100, 100, 80, START, Math.max(end, START + 0.5))} stroke={`url(#${gid})`} strokeWidth="14" fill="none"
                strokeLinecap="round"  />
        )}
        {limitAngle != null && <line x1={lx1} y1={ly1} x2={lx2} y2={ly2} stroke="#dc2626" strokeWidth="2.5" strokeDasharray="3 2" />}
        <text x="100" y="104" textAnchor="middle" className="gauge-value">{shown}</text>
        <text x="100" y="126" textAnchor="middle" className="gauge-unit">{unit.trim()}</text>
      </svg>
      <div className="gauge-spark">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={spark} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={`${gid}-s`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity={0.5} />
                <stop offset="100%" stopColor={color} stopOpacity={0} />
              </linearGradient>
            </defs>
            <YAxis hide domain={[0, "dataMax"]} />
            <Area type="monotone" dataKey={sparkKey} stroke={color} strokeWidth={2.5} fill={`url(#${gid}-s)`}
                  isAnimationActive={false} dot={false} connectNulls />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
