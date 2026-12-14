"""Per-host Isolation Forest models.

Every machine is different, so each host learns its own "normal":
  1. Learning phase: the first BASELINE_MINUTES of real readings are collected.
  2. An Isolation Forest is trained on them, and the mean and standard deviation of every
     feature are stored for the explanation.
  3. After that, every new reading is scored.

The ML flag is raised when
  * the Isolation Forest says "outlier" AND at least one feature is MIN_Z (3) standard
    deviations from normal (stops tiny outliers in perfectly normal data from alerting), or
  * a feature is EXTREME_Z (6) or more standard deviations from normal. Isolation Forest
    cannot extrapolate: a value far outside the range it saw while learning ends up in the
    same leaf as the largest training value and gets an ordinary score. The z-score check
    covers exactly that case.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

METRIC_FEATURES = ["cpu", "mem", "disk", "net_in", "net_out", "resp_ms", "error_count"]
AUTH_FEATURES = ["failed_logins", "distinct_ips", "distinct_users"]

# Minimum standard deviation per feature. Without this, a value that hardly ever changes
# (disk usage, for example) would look like a 50-sigma event after a 0.1% change.
STD_FLOOR = {"cpu": 3.0, "mem": 1.5, "disk": 0.5, "net_in": 20.0, "net_out": 20.0,
             "resp_ms": 30.0, "error_count": 1.0,
             "failed_logins": 1.0, "distinct_ips": 1.0, "distinct_users": 1.0}

MIN_Z = 3.0
EXTREME_Z = 6.0
CONTAMINATION = 0.01


def vectorize(record: dict, features: list[str]) -> np.ndarray:
    return np.array([float(record.get(f) or 0.0) for f in features], dtype=float)


@dataclass
class Score:
    ml_flag: bool
    ml_score: float          # Isolation Forest decision function: below 0 means outlier
    z_scores: dict
    top_feature: str
    top_z: float


class HostModel:
    def __init__(self, host_id: str, kind: str, features: list[str], baseline_size: int, model_dir: str):
        self.host_id = host_id
        self.kind = kind
        self.features = features
        self.baseline_size = baseline_size
        self.model_dir = model_dir
        self.samples: list[np.ndarray] = []
        self.model: IsolationForest | None = None
        self.mean: np.ndarray | None = None
        self.std: np.ndarray | None = None
        self.trained_at: float | None = None

    # ---------- state ----------
    @property
    def ready(self) -> bool:
        return self.model is not None

    @property
    def progress(self) -> int:
        return self.baseline_size if self.ready else len(self.samples)

    @property
    def path(self) -> str:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.host_id)
        return os.path.join(self.model_dir, f"{safe}_{self.kind}.joblib")

    def reset(self) -> None:
        self.samples, self.model, self.mean, self.std, self.trained_at = [], None, None, None, None
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass

    # ---------- learning ----------
    def add_baseline(self, x: np.ndarray) -> bool:
        """Add a normal sample. Returns True when this sample completed training."""
        if self.ready:
            return False
        self.samples.append(x)
        if len(self.samples) >= self.baseline_size:
            self.train(np.vstack(self.samples))
            self.samples = []
            return True
        return False

    def train(self, X: np.ndarray) -> None:
        self.model = IsolationForest(n_estimators=150, contamination=CONTAMINATION, random_state=42)
        self.model.fit(X)
        self.mean = X.mean(axis=0)
        floors = np.array([STD_FLOOR.get(f, 1.0) for f in self.features])
        self.std = np.maximum(X.std(axis=0), floors)
        self.trained_at = time.time()

    # ---------- scoring ----------
    def z_scores(self, x: np.ndarray) -> np.ndarray:
        return (x - self.mean) / self.std

    def score(self, x: np.ndarray) -> Score | None:
        if not self.ready:
            return None
        z = self.z_scores(x)
        decision = float(self.model.decision_function(x.reshape(1, -1))[0])
        outlier = self.model.predict(x.reshape(1, -1))[0] == -1
        idx = int(np.argmax(np.abs(z)))
        top_z = float(z[idx])
        ml_flag = bool((outlier and abs(top_z) >= MIN_Z) or abs(top_z) >= EXTREME_Z)
        return Score(ml_flag, decision, {f: round(float(v), 2) for f, v in zip(self.features, z, strict=True)},
                     self.features[idx], top_z)

    def normal_value(self, feature: str) -> float:
        return float(self.mean[self.features.index(feature)])

    # ---------- persistence ----------
    def save(self) -> None:
        os.makedirs(self.model_dir, exist_ok=True)
        joblib.dump({"model": self.model, "mean": self.mean, "std": self.std, "features": self.features,
                     "trained_at": self.trained_at}, self.path)

    def load(self) -> bool:
        if not os.path.exists(self.path):
            return False
        data = joblib.load(self.path)
        if data.get("features") != self.features:
            return False
        self.model, self.mean, self.std = data["model"], data["mean"], data["std"]
        self.trained_at = data.get("trained_at")
        return True
