"""Preprocess the real LogHub HDFS_v1 log into one row per data block.

For every block: the ordered sequence of log templates, the number of events, the number
of distinct event types and the number of WARN/ERROR/FATAL lines. Labels come from
anomaly_label.csv (Normal / Anomaly).

Usage:
    python offline/hdfs_preprocess.py                      # first 2,000,000 lines (about 10 min)
    python offline/hdfs_preprocess.py --max-lines 0        # all 11,175,629 lines
    python offline/hdfs_preprocess.py --parser regex       # faster, no Drain3
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path

from log_parsing import BLOCK_ID, TemplateParser, parse_hdfs_line

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE / "datasets" / "HDFS_v1"
OUT_DIR = HERE / "datasets" / "processed"


def find_file(base: Path, name: str) -> Path:
    for p in [base / name, base / "preprocessed" / name, *base.rglob(name)]:
        if p.exists():
            return p
    raise FileNotFoundError(f"{name} not found under {base}. Download HDFS_v1 first (see offline/README.md).")


def load_labels(path: Path) -> dict[str, int]:
    labels = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            labels[row["BlockId"]] = 1 if row["Label"].strip().lower() == "anomaly" else 0
    return labels


def preprocess(log_path: Path, label_path: Path, max_lines: int, parser_name: str) -> dict:
    parser = TemplateParser(use_drain3=(parser_name == "drain3"))
    seqs: dict[str, list[int]] = defaultdict(list)
    warn: dict[str, int] = defaultdict(int)
    start = time.time()
    n = 0
    with open(log_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if max_lines and n >= max_lines:
                break
            n += 1
            parsed = parse_hdfs_line(line)
            if not parsed:
                continue
            level, component, content = parsed
            blocks = set(BLOCK_ID.findall(content))
            if not blocks:
                continue
            tid = parser.template_id(component, content)
            for b in blocks:
                seqs[b].append(tid)
                if level in ("WARN", "ERROR", "FATAL"):
                    warn[b] += 1
            if n % 500_000 == 0:
                print(f"  {n:,} lines, {len(seqs):,} blocks, {time.time() - start:.0f} s")

    labels = load_labels(label_path)
    block_ids = [b for b in seqs if b in labels]
    print(f"Parsed {n:,} lines with {parser.name}: {len(block_ids):,} labelled blocks, "
          f"{len(parser.template_texts())} templates, {time.time() - start:.0f} s")
    return {
        "parser": parser.name,
        "lines": n,
        "blocks": [
            {"block_id": b, "label": labels[b], "sequence": seqs[b], "n_events": len(seqs[b]),
             "n_distinct": len(set(seqs[b])), "n_warn": warn.get(b, 0)}
            for b in block_ids
        ],
        "templates": {str(k): v for k, v in parser.template_texts().items()},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(DEFAULT_DIR))
    ap.add_argument("--max-lines", type=int, default=2_000_000, help="0 = whole file")
    ap.add_argument("--parser", choices=["drain3", "regex"], default="drain3")
    args = ap.parse_args()

    base = Path(args.data_dir)
    data = preprocess(find_file(base, "HDFS.log"), find_file(base, "anomaly_label.csv"), args.max_lines, args.parser)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "hdfs_blocks.json"
    out.write_text(json.dumps(data))
    anomalies = sum(b["label"] for b in data["blocks"])
    print(f"Saved {out} ({len(data['blocks']):,} blocks, {anomalies:,} labelled Anomaly)")


if __name__ == "__main__":
    main()
