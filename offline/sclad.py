"""SCLAD: Statistical Clustering-based Log Anomaly Detection.

Following Horváth et al., "Anomaly Detection Algorithms for Real-Time Log Data Analysis
at Scale", IEEE Access, 2025:
  1. Log lines are parsed into templates (Drain3).
  2. Each group of logs (here: one HDFS block) becomes a document of template tokens,
     turned into a TF-IDF vector (rare, distinctive templates weigh more).
  3. K-Means clusters the vectors. The number of clusters is chosen with the elbow method.
  4. For every cluster, the mean and standard deviation of the members' distance to the
     centroid are computed. A point further than mean + k * std (default k = 3) from its
     centroid is an anomaly.

Optional extension (min_cluster_frac, off by default): when many anomalies look alike they
form their own small cluster and sit close to its centre, so step 4 misses them. With
min_cluster_frac = 0.05, every member of a cluster holding under 5 % of the data is also
flagged. evaluate.py reports this as a separate row so both versions can be compared.
"""
from __future__ import annotations

import numpy as np
from sklearn.cluster import KMeans, MiniBatchKMeans
from sklearn.feature_extraction.text import TfidfVectorizer


def to_document(sequence: list[int]) -> str:
    return " ".join(f"E{t}" for t in sequence)


def elbow_k(inertias: list[float], ks: list[int]) -> int:
    """The knee: the point furthest from the straight line between the first and last point."""
    x = np.array(ks, dtype=float)
    y = np.array(inertias, dtype=float)
    if len(x) < 3:
        return int(x[0])
    x_n = (x - x.min()) / (x.max() - x.min())
    y_n = (y - y.min()) / ((y.max() - y.min()) or 1.0)
    # distance from each point to the line from (0, y_n[0]) to (1, y_n[-1])
    x1, y1, x2, y2 = 0.0, y_n[0], 1.0, y_n[-1]
    dist = np.abs((y2 - y1) * x_n - (x2 - x1) * y_n + x2 * y1 - y2 * x1) / np.hypot(y2 - y1, x2 - x1)
    return int(x[int(np.argmax(dist))])


class SCLAD:
    def __init__(self, k_std: float = 3.0, k_range: tuple[int, int] = (2, 12), n_clusters: int | None = None,
                 random_state: int = 42, min_cluster_frac: float = 0.0):
        self.k_std = k_std
        self.min_cluster_frac = min_cluster_frac
        self.cluster_frac: np.ndarray | None = None
        self.k_range = k_range
        self.n_clusters = n_clusters
        self.random_state = random_state
        self.vectorizer = TfidfVectorizer(token_pattern=r"E\d+", lowercase=False)
        self.kmeans = None
        self.inertias: list[float] = []
        self.ks: list[int] = []
        self.cluster_mean: np.ndarray | None = None
        self.cluster_std: np.ndarray | None = None

    def _kmeans(self, k: int, n_samples: int):
        if n_samples > 20_000:
            return MiniBatchKMeans(n_clusters=k, random_state=self.random_state, batch_size=4096, n_init=3)
        return KMeans(n_clusters=k, random_state=self.random_state, n_init=5)

    def fit(self, documents: list[str]) -> SCLAD:
        X = self.vectorizer.fit_transform(documents)
        n = X.shape[0]
        if self.n_clusters is None:
            lo, hi = self.k_range
            hi = min(hi, n - 1)
            self.ks = list(range(lo, hi + 1))
            self.inertias = [float(self._kmeans(k, n).fit(X).inertia_) for k in self.ks]
            self.n_clusters = elbow_k(self.inertias, self.ks)
        self.kmeans = self._kmeans(self.n_clusters, n).fit(X)
        dist = self._distances(X)
        labels = self.kmeans.labels_
        self.cluster_mean = np.zeros(self.n_clusters)
        self.cluster_std = np.zeros(self.n_clusters)
        self.cluster_frac = np.bincount(labels, minlength=self.n_clusters) / n
        for c in range(self.n_clusters):
            d = dist[labels == c]
            if len(d):
                self.cluster_mean[c] = d.mean()
                self.cluster_std[c] = d.std()
        return self

    def _distances(self, X) -> np.ndarray:
        all_d = self.kmeans.transform(X)
        return all_d[np.arange(X.shape[0]), self.kmeans.predict(X)]

    def score(self, documents: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """Returns (anomaly flag 0/1, distance in cluster standard deviations)."""
        X = self.vectorizer.transform(documents)
        clusters = self.kmeans.predict(X)
        dist = self._distances(X)
        std = np.maximum(self.cluster_std[clusters], 1e-9)
        z = (dist - self.cluster_mean[clusters]) / std
        flags = z > self.k_std
        if self.min_cluster_frac > 0:
            flags |= self.cluster_frac[clusters] < self.min_cluster_frac
        return flags.astype(int), z
