# Offline evaluation on real LogHub datasets

The live system has no labels (nobody marks real readings as attacks), so detection quality is
measured offline on public, labelled data.

## 1. Download the data (once, about 180 MB)

```bash
mkdir -p offline/datasets && cd offline/datasets
wget -O HDFS_v1.zip "https://zenodo.org/records/8196385/files/HDFS_v1.zip?download=1"
unzip HDFS_v1.zip -d HDFS_v1 && rm HDFS_v1.zip
wget -O Linux.tar.gz "https://zenodo.org/records/8196385/files/Linux.tar.gz?download=1"
mkdir -p Linux && tar -xzf Linux.tar.gz -C Linux && rm Linux.tar.gz
cd ../..
```

`offline/datasets/` is in `.gitignore`. Never commit it.

## 2. Install

```bash
pip install -r offline/requirements.txt
```

## 3. HDFS_v1 (labelled)

```bash
python offline/hdfs_preprocess.py                    # first 2,000,000 lines with Drain3
python offline/hdfs_preprocess.py --max-lines 0      # all 11,175,629 lines (slow with Drain3)
python offline/hdfs_preprocess.py --max-lines 0 --parser regex   # all lines, fast regex parser
python offline/evaluate.py
```

Results go to `offline/results/results.md` with the elbow plot and confusion matrices.

| Detector | Idea |
| --- | --- |
| SCLAD | Drain3 templates → TF-IDF per block → K-Means (k by elbow) → flag distance > mean + 3σ of its cluster |
| SCLAD + small clusters | Extension: also flags members of clusters holding < 5 % of blocks (anomalies that look alike form their own small cluster) |
| Isolation Forest | Per-block event counts, distinct events, warning count |
| Rule baseline | Block has any WARN / ERROR / FATAL line |

All detectors are unsupervised; the labels in `anomaly_label.csv` are used only to score them.
When you report numbers, report the ones from your own run and say how many lines were used.

## 4. Linux (unlabelled)

```bash
python offline/linux_analysis.py
```

Groups the log per minute (events, failed logins, unknown users, remote hosts) and applies the
live system's login rule and an Isolation Forest. Output: `offline/results/linux_results.md`.
There are no labels, so it reports what was flagged, not accuracy.
