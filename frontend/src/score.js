const FEATURES = [
  ["cpu", 3],
  ["mem", 1.5],
  ["resp_ms", 30],
  ["error_count", 1],
];

function numberFrom(record, key) {
  const raw = record?.[key];
  if (raw === null || raw === undefined || raw === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

export function calculateAnomalyScore(reading, previousReadings) {
  let score = 0;
  const history = previousReadings.slice(-150);

  for (const [feature, floor] of FEATURES) {
    const value = numberFrom(reading, feature);
    if (value === null) continue;

    const values = history.map((point) => numberFrom(point, feature)).filter((item) => item !== null);
    if (!values.length) continue;

    const mean = values.reduce((sum, item) => sum + item, 0) / values.length;
    const variance = values.reduce((sum, item) => sum + (item - mean) ** 2, 0) / values.length;
    score = Math.max(score, Math.abs(value - mean) / Math.max(Math.sqrt(variance), floor));
  }

  return Math.min(score, 10);
}

export function scoreSeries(readings) {
  return readings.map((reading, index) => ({
    ...reading,
    score: calculateAnomalyScore(reading, readings.slice(Math.max(0, index - 150), index)),
  }));
}
