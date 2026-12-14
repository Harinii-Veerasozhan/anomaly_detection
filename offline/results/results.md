# Offline evaluation on LogHub HDFS_v1

Data: 2,000,000 real log lines, 108,047 labelled blocks, 5,350 labelled Anomaly (4.95%). Template parser: Drain3.
SCLAD: 7 clusters (elbow method), threshold k = 3 standard deviations.

| Detector | Precision | Recall | F1 | TP | FP | FN | TN | Time (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SCLAD | 0.891 | 0.334 | 0.486 | 1,787 | 219 | 3,563 | 102,478 | 2.3 |
| SCLAD + small clusters (<5%) | 0.465 | 0.577 | 0.515 | 3,088 | 3,555 | 2,262 | 99,142 | 2.3 |
| Isolation Forest | 0.206 | 0.599 | 0.306 | 3,205 | 12,380 | 2,145 | 90,317 | 4.6 |
| Rule baseline | 0.029 | 0.350 | 0.053 | 1,870 | 63,016 | 3,480 | 39,681 | 0.0 |

All three detectors are unsupervised: labels were used only for scoring.

![Elbow](elbow.png)
![confusion_sclad.png](confusion_sclad.png)
![confusion_sclad___small_clusters___5.png](confusion_sclad___small_clusters___5.png)
![confusion_isolation_forest.png](confusion_isolation_forest.png)
![confusion_rule_baseline.png](confusion_rule_baseline.png)
