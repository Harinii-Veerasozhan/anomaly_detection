"""Hybrid severity: combines the ML result, the rule result and the forecast."""
from __future__ import annotations

RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}


def classify(ml_flag: bool, rule_flag: bool, predicted: bool = False) -> str | None:
    """HIGH   = Isolation Forest AND a rule both flag it
    MEDIUM = only one of the two flags it
    LOW    = only the early-warning forecast flags it
    None   = normal
    """
    if ml_flag and rule_flag:
        return "HIGH"
    if ml_flag or rule_flag:
        return "MEDIUM"
    if predicted:
        return "LOW"
    return None


def higher(a: str | None, b: str | None) -> str | None:
    if a is None:
        return b
    if b is None:
        return a
    return a if RANK[a] >= RANK[b] else b
