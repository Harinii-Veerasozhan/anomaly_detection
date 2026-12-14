"""Human-readable explanations and remediation choices (pure functions)."""
from __future__ import annotations

from .rules import LABELS, UNITS, RuleHit

REMEDIATION = {
    "cpu": "Restart the busiest process / service",
    "mem": "Restart the service using the most memory",
    "disk": "Clean temporary files and rotate old logs",
    "resp_ms": "Restart the application service",
    "error_count": "Restart the application service",
    "net_in": "Rate-limit incoming traffic",
    "net_out": "Rate-limit outgoing traffic",
}


def explain_metrics(record: dict, rule_hits: list[RuleHit], score, normal_of) -> tuple[str, str, str | None, float | None]:
    """Returns (anomaly_type, explanation, top_feature, top_z)."""
    parts = [h.describe() for h in rule_hits]
    top_feature, top_z = None, None
    if score is not None:
        top_feature, top_z = score.top_feature, score.top_z
        if score.ml_flag:
            label = LABELS.get(top_feature, top_feature)
            unit = UNITS.get(top_feature, "")
            value = record.get(top_feature) or 0
            parts.append(f"ML: {label} = {value:g}{unit} is {abs(top_z):.1f} standard deviations "
                         f"{'above' if top_z > 0 else 'below'} this machine's normal ({normal_of(top_feature):.1f}{unit})")
    anomaly_type = rule_hits[0].feature if rule_hits else (top_feature or "unknown")
    if record.get("top_process") and anomaly_type in ("cpu", "mem"):
        parts.append(f"busiest process: {record['top_process']}")
    return anomaly_type, ". ".join(parts) + ".", top_feature, top_z


def explain_auth(feats: dict, rule_hit: RuleHit | None, score, top_ip: str | None, users: list[str]) -> str:
    parts = [f"{feats['failed_logins']} failed logins in the last 60 s from "
             f"{feats['distinct_ips']} IP(s), {feats['distinct_users']} username(s)"]
    if top_ip:
        parts.append(f"most attempts from {top_ip}")
    if users:
        parts.append("usernames tried: " + ", ".join(users))
    if rule_hit:
        parts.append(f"limit is {rule_hit.threshold:g} per minute")
    if score is not None and score.ml_flag:
        parts.append(f"ML: {abs(score.top_z):.1f} standard deviations above this host's normal login pattern")
    return ". ".join(parts) + "."


def remediation_for(anomaly_type: str, record: dict | None = None) -> tuple[str, str | None]:
    action = REMEDIATION.get(anomaly_type, "Notify the on-call administrator")
    target = (record or {}).get("top_process") if anomaly_type in ("cpu", "mem") else None
    return action + " (simulated)", target
