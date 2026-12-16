import React, { useEffect, useRef, useState } from "react";

// Small, dependency-free SVG charts for the live dashboard.

export function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver((entries) => setWidth(Math.max(200, entries[0].contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, width];
}

/** Smooth curve through points (monotone cubic), so lines look like waves, not zig-zags. */
export function smoothPath(pts) {
  if (pts.length === 0) return "";
  if (pts.length === 1) return `M${pts[0][0]},${pts[0][1]}`;
  const n = pts.length;
  const dx = [];
  const m = [];
  for (let i = 0; i < n - 1; i += 1) {
    dx.push(pts[i + 1][0] - pts[i][0] || 1e-6);
    m.push((pts[i + 1][1] - pts[i][1]) / (dx[i]));
  }
  const t = [m[0]];
  for (let i = 1; i < n - 1; i += 1) t.push(m[i - 1] * m[i] <= 0 ? 0 : (m[i - 1] + m[i]) / 2);
  t.push(m[n - 2]);
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i += 1) {
    const h = dx[i] / 3;
    d += ` C${(pts[i][0] + h).toFixed(1)},${(pts[i][1] + t[i] * h).toFixed(1)} ${(pts[i + 1][0] - h).toFixed(1)},${(pts[i + 1][1] - t[i + 1] * h).toFixed(1)} ${pts[i + 1][0].toFixed(1)},${pts[i + 1][1].toFixed(1)}`;
  }
  return d;
}

const fmtClock = (t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const fmtHM = (t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/**
 * Streaming line/area chart.
 * data: [{t, key1, key2...}]  series: [{key, label, color, area}]
 * markers: [{t, y, label, severity}]  threshold: number  windowMs: visible time span
 */
export function LiveChart({ data, series, height = 280, yMax = 100, yUnit = "%", threshold, thresholdLabel = "limit",
  markers = [], windowMs = 5 * 60 * 1000, now = Date.now(), dangerAbove }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState(null);
  const pad = { l: 42, r: 14, t: 14, b: 26 };
  const w = width - pad.l - pad.r;
  const h = height - pad.t - pad.b;
  const t0 = now - windowMs;
  const visible = data.filter((d) => d.t >= t0 - 4000);
  const maxVal = yMax === "auto"
    ? Math.max(1, ...visible.flatMap((d) => series.map((s) => d[s.key] || 0)), threshold || 0) * 1.15
    : yMax;
  const x = (t) => pad.l + ((t - t0) / windowMs) * w;
  const y = (v) => pad.t + h - (Math.min(Math.max(v || 0, 0), maxVal) / maxVal) * h;
  const ticksY = [0, 0.25, 0.5, 0.75, 1].map((f) => f * maxVal);
  const ticksX = [];
  for (let tt = Math.ceil(t0 / 60000) * 60000; tt <= now; tt += 60000) ticksX.push(tt);
  const gid = useRef(`lc${Math.random().toString(36).slice(2, 8)}`).current;

  const onMove = (e) => {
    if (!visible.length) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const tx = t0 + ((e.clientX - rect.left - pad.l) / w) * windowMs;
    let best = visible[0];
    for (const d of visible) if (Math.abs(d.t - tx) < Math.abs(best.t - tx)) best = d;
    setHover(best);
  };

  return (
    <div ref={ref} className="lc" style={{ height }}>
      <svg width={width} height={height} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        <defs>
          {series.map((s) => (
            <linearGradient key={s.key} id={`${gid}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity="0.22" />
              <stop offset="100%" stopColor={s.color} stopOpacity="0" />
            </linearGradient>
          ))}
          {dangerAbove != null && (
            <linearGradient id={`${gid}-danger`} x1="0" y1={pad.t} x2="0" y2={pad.t + h} gradientUnits="userSpaceOnUse">
              <stop offset={`${((maxVal - dangerAbove) / maxVal) * 100}%`} stopColor="#dc2626" />
              <stop offset={`${((maxVal - dangerAbove) / maxVal) * 100}%`} stopColor="#2563eb" />
            </linearGradient>
          )}
          <clipPath id={`${gid}-clip`}><rect x={pad.l} y={0} width={w} height={height} /></clipPath>
        </defs>
        {ticksY.map((v) => (
          <g key={v}>
            <line x1={pad.l} x2={pad.l + w} y1={y(v)} y2={y(v)} stroke="#eef2f7" />
            <text x={pad.l - 8} y={y(v) + 4} textAnchor="end" className="lc-axis">{Math.round(v)}{yUnit}</text>
          </g>
        ))}
        {ticksX.map((tt) => (
          <text key={tt} x={x(tt)} y={height - 6} textAnchor="middle" className="lc-axis">{fmtHM(tt)}</text>
        ))}
        {threshold != null && threshold <= maxVal && (
          <g>
            <line x1={pad.l} x2={pad.l + w} y1={y(threshold)} y2={y(threshold)} stroke="#dc2626" strokeDasharray="6 5" strokeWidth="1.5" />
            <text x={pad.l + w - 4} y={y(threshold) - 6} textAnchor="end" className="lc-limit">{thresholdLabel}</text>
          </g>
        )}
        <g clipPath={`url(#${gid}-clip)`}>
          {series.map((s) => {
            const pts = visible.filter((d) => d[s.key] != null).map((d) => [x(d.t), y(d[s.key])]);
            if (pts.length < 2) return null;
            const line = smoothPath(pts);
            const stroke = dangerAbove != null ? `url(#${gid}-danger)` : s.color;
            return (
              <g key={s.key}>
                {s.area !== false && (
                  <path d={`${line} L${pts[pts.length - 1][0]},${pad.t + h} L${pts[0][0]},${pad.t + h} Z`} fill={`url(#${gid}-${s.key})`} />
                )}
                <path d={line} fill="none" stroke={stroke} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
              </g>
            );
          })}
          {markers.filter((mk) => mk.t >= t0).map((mk, i) => (
            <g key={`${mk.t}-${i}`} transform={`translate(${x(mk.t)},${y(mk.y)})`}>
              <circle r="11" fill={mk.severity === "HIGH" ? "#dc2626" : "#d97706"} opacity="0.18" className="lc-pulse" />
              <circle r="5.5" fill={mk.severity === "HIGH" ? "#dc2626" : "#d97706"} stroke="#fff" strokeWidth="2" />
              {mk.label && <text y="-14" textAnchor="middle" className="lc-mark">{mk.label}</text>}
            </g>
          ))}
        </g>
        {hover && (
          <g>
            <line x1={x(hover.t)} x2={x(hover.t)} y1={pad.t} y2={pad.t + h} stroke="#94a3b8" strokeDasharray="3 3" />
            {series.map((s) => hover[s.key] != null && (
              <circle key={s.key} cx={x(hover.t)} cy={y(hover[s.key])} r="4" fill={s.color} stroke="#fff" strokeWidth="2" />
            ))}
          </g>
        )}
      </svg>
      {hover && (
        <div className="lc-tip" style={{ left: Math.min(x(hover.t) + 12, width - 170), top: 8 }}>
          <div className="lc-tip-time">{fmtClock(hover.t)}</div>
          {series.map((s) => hover[s.key] != null && (
            <div key={s.key}><i style={{ background: s.color }} />{s.label}<b>{Number(hover[s.key]).toFixed(1)}{yUnit}</b></div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Sparkline({ values, color = "#2563eb", height = 34 }) {
  const [ref, width] = useWidth();
  const v = values.filter((n) => n != null);
  if (v.length < 2) return <div ref={ref} style={{ height }} />;
  const max = Math.max(...v, 1);
  const min = Math.min(...v, 0);
  const pts = v.map((n, i) => [(i / (v.length - 1)) * width, height - 3 - ((n - min) / (max - min || 1)) * (height - 6)]);
  const line = smoothPath(pts);
  return (
    <div ref={ref} style={{ height }}>
      <svg width={width} height={height}>
        <path d={`${line} L${width},${height} L0,${height} Z`} fill={color} opacity="0.1" />
        <path d={line} fill="none" stroke={color} strokeWidth="2" />
      </svg>
    </div>
  );
}

export function Ring({ value, size = 120, color, label }) {
  const r = (size - 14) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(100, value));
  return (
    <svg width={size} height={size} className="ring">
      <circle cx={size / 2} cy={size / 2} r={r} stroke="#eef2f7" strokeWidth="12" fill="none" />
      <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth="12" fill="none" strokeLinecap="round"
              strokeDasharray={`${(v / 100) * c} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`}
              style={{ transition: "stroke-dasharray 0.8s ease" }} />
      <text x="50%" y="48%" textAnchor="middle" className="ring-value" fill={color}>{Math.round(v)}</text>
      <text x="50%" y="66%" textAnchor="middle" className="ring-label">{label}</text>
    </svg>
  );
}

export function Donut({ parts, size = 150, center, sub }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  const r = (size - 22) / 2;
  const c = 2 * Math.PI * r;
  let offset = 0;
  return (
    <svg width={size} height={size}>
      <circle cx={size / 2} cy={size / 2} r={r} stroke="#eef2f7" strokeWidth="18" fill="none" />
      {total > 0 && parts.map((p) => {
        const len = (p.value / total) * c;
        const el = (
          <circle key={p.label} cx={size / 2} cy={size / 2} r={r} stroke={p.color} strokeWidth="18" fill="none"
                  strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-offset} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
        );
        offset += len;
        return el;
      })}
      <text x="50%" y="49%" textAnchor="middle" className="donut-value">{center}</text>
      <text x="50%" y="63%" textAnchor="middle" className="donut-sub">{sub}</text>
    </svg>
  );
}
