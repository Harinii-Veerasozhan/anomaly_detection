"""Analyse the real LogHub Linux log (unlabelled) with the live auth detector's logic.

The log is grouped per minute into: total events, failed logins, unknown-user events and
distinct remote hosts. Then:
  * the rule from the live system (more than 10 failed logins per minute), and
  * an Isolation Forest on the four features
flag suspicious minutes. There are no labels, so this reports what was found (counts and
the top minutes), not precision or recall.

Usage:
    python offline/linux_analysis.py
"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest

HERE = Path(__file__).resolve().parent
DEFAULT_LOG = HERE / "datasets" / "Linux" / "Linux.log"
RESULTS = HERE / "results"

LINE = re.compile(r"^(?P<ts>[A-Z][a-z]{2}\s+\d+\s\d\d:\d\d:\d\d) (?P<host>\S+) (?P<proc>[^:]+): (?P<msg>.*)$")
RHOST = re.compile(r"rhost=(\S+)")
FEATURES = ["events", "failed_logins", "unknown_user", "distinct_rhosts"]


def parse_minute_features(lines, year: int = 2005) -> tuple[list[datetime], np.ndarray]:
    minutes: dict[datetime, dict] = defaultdict(lambda: {"events": 0, "failed_logins": 0, "unknown_user": 0, "rhosts": set()})
    for line in lines:
        m = LINE.match(line.strip())
        if not m:
            continue
        try:
            ts = datetime.strptime(f"{year} {' '.join(m.group('ts').split())}", "%Y %b %d %H:%M:%S")
        except ValueError:
            continue
        key = ts.replace(second=0)
        f = minutes[key]
        f["events"] += 1
        msg = m.group("msg")
        if "authentication failure" in msg or "Failed password" in msg:
            f["failed_logins"] += 1
            rh = RHOST.search(msg)
            if rh and rh.group(1):
                f["rhosts"].add(rh.group(1))
        if "user unknown" in msg or "Invalid user" in msg or "unknown user" in msg:
            f["unknown_user"] += 1
    keys = sorted(minutes)
    X = np.array([[minutes[k]["events"], minutes[k]["failed_logins"], minutes[k]["unknown_user"],
                   len(minutes[k]["rhosts"])] for k in keys], dtype=float)
    return keys, X


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=str(DEFAULT_LOG))
    ap.add_argument("--failed-threshold", type=float, default=10)
    args = ap.parse_args()
    path = Path(args.log)
    if not path.exists():
        raise SystemExit(f"{path} not found. Download the LogHub Linux log first (see offline/README.md).")

    with open(path, encoding="utf-8", errors="replace") as fh:
        keys, X = parse_minute_features(fh)
    rule = X[:, 1] > args.failed_threshold
    iforest = IsolationForest(n_estimators=200, contamination="auto", random_state=42).fit(X)
    ml = iforest.predict(X) == -1
    score = -iforest.decision_function(X)
    both = rule & ml

    RESULTS.mkdir(exist_ok=True)
    top = np.argsort(-score)[:15]
    lines = [
        "# Linux auth log analysis (LogHub Linux, unlabelled)",
        "",
        f"{len(keys):,} active minutes, {int(X[:, 0].sum()):,} events, {int(X[:, 1].sum()):,} failed logins.",
        "",
        "| Detector | Minutes flagged |",
        "| --- | --- |",
        f"| Rule: more than {args.failed_threshold:g} failed logins/min | {int(rule.sum()):,} |",
        f"| Isolation Forest | {int(ml.sum()):,} |",
        f"| Both (= HIGH in the live system) | {int(both.sum()):,} |",
        "",
        "## Most anomalous minutes (Isolation Forest)",
        "",
        "| Minute | Events | Failed logins | Unknown user | Remote hosts | Rule | HIGH |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i in top:
        e, f, u, r = X[i].astype(int)
        lines.append(f"| {keys[i]:%b %d %H:%M} | {e} | {f} | {u} | {r} | {'yes' if rule[i] else '-'} | {'yes' if both[i] else '-'} |")
    lines += ["", "No ground-truth labels exist for this log, so precision and recall cannot be computed."]
    (RESULTS / "linux_results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:9]))
    print(f"\nSaved {RESULTS / 'linux_results.md'}")


if __name__ == "__main__":
    main()
