"""Evaluate the detectors on the real, labelled LogHub HDFS_v1 data.

Run hdfs_preprocess.py first. Then:
    python offline/evaluate.py

Detectors compared (all unsupervised: the labels are used ONLY to score them):
  * SCLAD: TF-IDF of template sequences + K-Means (elbow) + k-sigma distance rule
  * SCLAD + small clusters: extension that also flags members of very small clusters
  * Isolation Forest on per-block event counts (the model family used live)
  * Rule baseline: a block is anomalous if it has any WARN / ERROR / FATAL line

Outputs in offline/results/: results.md, elbow.png, confusion_*.png, predictions.csv
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy.sparse import csr_matrix, hstack  # noqa: E402
from sklearn.ensemble import IsolationForest  # noqa: E402
from sklearn.feature_extraction.text import CountVectorizer  # noqa: E402
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support  # noqa: E402

from sclad import SCLAD, to_document  # noqa: E402

HERE = Path(__file__).resolve().parent
PROCESSED = HERE / "datasets" / "processed" / "hdfs_blocks.json"
RESULTS = HERE / "results"


def metrics(y_true, y_pred) -> dict:
    p, r, f, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {"precision": p, "recall": r, "f1": f, "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn)}


def plot_confusion(name: str, m: dict) -> str:
    cm = np.array([[m["tn"], m["fp"]], [m["fn"], m["tp"]]])
    fig, ax = plt.subplots(figsize=(4, 3.6))
    ax.imshow(cm, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, f"{cm[i, j]:,}", ha="center", va="center",
                    color="white" if cm[i, j] > cm.max() / 2 else "black", fontsize=12)
    ax.set_xticks([0, 1], ["Normal", "Anomaly"])
    ax.set_yticks([0, 1], ["Normal", "Anomaly"])
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual (label)")
    ax.set_title(name)
    fig.tight_layout()
    slug = "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")
    fname = f"confusion_{slug}.png"
    fig.savefig(RESULTS / fname, dpi=120)
    plt.close(fig)
    return fname


def plot_elbow(model: SCLAD) -> str | None:
    if not model.ks:
        return None
    fig, ax = plt.subplots(figsize=(5, 3.4))
    ax.plot(model.ks, model.inertias, marker="o")
    ax.axvline(model.n_clusters, color="red", linestyle="--", label=f"chosen k = {model.n_clusters}")
    ax.set_xlabel("Number of clusters (k)")
    ax.set_ylabel("Inertia")
    ax.set_title("SCLAD elbow method")
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS / "elbow.png", dpi=120)
    plt.close(fig)
    return "elbow.png"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k-std", type=float, default=3.0, help="SCLAD threshold in standard deviations")
    ap.add_argument("--clusters", type=int, default=None, help="Fix the number of clusters (skip the elbow)")
    ap.add_argument("--min-cluster-frac", type=float, default=0.05,
                    help="Extension row: clusters smaller than this share of the data count as anomalous")
    args = ap.parse_args()

    if not PROCESSED.exists():
        raise SystemExit(f"{PROCESSED} not found. Run: python offline/hdfs_preprocess.py")
    data = json.loads(PROCESSED.read_text())
    blocks = data["blocks"]
    y = np.array([b["label"] for b in blocks])
    docs = [to_document(b["sequence"]) for b in blocks]
    print(f"{len(blocks):,} blocks ({y.sum():,} anomalies, {y.mean():.1%}) from {data['lines']:,} lines, parser {data['parser']}")
    RESULTS.mkdir(exist_ok=True)

    results = {}
    timings = {}

    t = time.time()
    sclad = SCLAD(k_std=args.k_std, n_clusters=args.clusters).fit(docs)
    sclad_pred, sclad_z = sclad.score(docs)
    timings["SCLAD"] = time.time() - t
    results["SCLAD"] = metrics(y, sclad_pred)

    # Extension: also flag members of very small clusters (same clustering, no refit).
    sclad.min_cluster_frac = args.min_cluster_frac
    small_pred, _ = sclad.score(docs)
    sclad.min_cluster_frac = 0.0
    name_small = f"SCLAD + small clusters (<{args.min_cluster_frac:.0%})"
    results[name_small] = metrics(y, small_pred)
    timings[name_small] = timings["SCLAD"]

    t = time.time()
    counts = CountVectorizer(token_pattern=r"E\d+", lowercase=False).fit_transform(docs)
    extra = csr_matrix(np.array([[b["n_events"], b["n_distinct"], b["n_warn"]] for b in blocks], dtype=float))
    X = hstack([counts, extra]).tocsr()
    iforest = IsolationForest(n_estimators=200, contamination="auto", random_state=42, n_jobs=-1)
    if_pred = (iforest.fit_predict(X) == -1).astype(int)
    timings["Isolation Forest"] = time.time() - t
    results["Isolation Forest"] = metrics(y, if_pred)

    rule_pred = np.array([1 if b["n_warn"] > 0 else 0 for b in blocks])
    results["Rule baseline"] = metrics(y, rule_pred)
    timings["Rule baseline"] = 0.0

    images = {name: plot_confusion(name, m) for name, m in results.items()}
    elbow = plot_elbow(sclad)

    with open(RESULTS / "predictions.csv", "w") as fh:
        fh.write("block_id,label,sclad,sclad_z,isolation_forest,rule\n")
        for b, s, z, i, r in zip(blocks, sclad_pred, sclad_z, if_pred, rule_pred, strict=True):
            fh.write(f"{b['block_id']},{b['label']},{s},{z:.3f},{i},{r}\n")

    lines = [
        "# Offline evaluation on LogHub HDFS_v1",
        "",
        f"Data: {data['lines']:,} real log lines, {len(blocks):,} labelled blocks, "
        f"{int(y.sum()):,} labelled Anomaly ({y.mean():.2%}). Template parser: {data['parser']}.",
        f"SCLAD: {sclad.n_clusters} clusters (elbow method), threshold k = {args.k_std:g} standard deviations.",
        "",
        "| Detector | Precision | Recall | F1 | TP | FP | FN | TN | Time (s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, m in results.items():
        lines.append(f"| {name} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | {m['tp']:,} | "
                     f"{m['fp']:,} | {m['fn']:,} | {m['tn']:,} | {timings[name]:.1f} |")
    lines += ["", "All three detectors are unsupervised: labels were used only for scoring.", ""]
    if elbow:
        lines.append(f"![Elbow]({elbow})")
    for img in images.values():
        lines.append(f"![{img}]({img})")
    (RESULTS / "results.md").write_text("\n".join(lines) + "\n")

    print("\n".join(lines[5:5 + len(results) + 2]))
    print(f"\nSaved results to {RESULTS}/results.md")


if __name__ == "__main__":
    main()
