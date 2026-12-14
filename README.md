# Real-Time Anomaly Detection in IT System Logs Using Streaming Analytics

A monitoring agent on each machine streams **real** system metrics, error logs and login
attempts through **Kafka** to a hybrid **Isolation Forest + rules** detector. Every anomaly gets a
severity (LOW / MEDIUM / HIGH) and a plain-language explanation. Anomalies are stored in
**PostgreSQL**, pushed live to a **React** dashboard, and HIGH ones also send an **SMS**.

No simulated data is used in the live system. Everything shown comes from real machines.

```
 agent (laptop / Codespace) --HTTPS--> FastAPI /api/ingest --> Kafka (system-logs, auth-logs)
 dashboard logins ----------------------------^                        |
                                                                       v
 React dashboard <--WebSocket-- FastAPI <--LISTEN/NOTIFY-- PostgreSQL <-- detector (IF + rules + forecast)
                                                                 |
                                                                 +--> notifier --> SMS (Twilio or simulated)
```

## What runs where

| Part | Folder | Technology | Port |
| --- | --- | --- | --- |
| Monitoring agent | `agent/` | Python, psutil | runs on each monitored machine |
| Backend API | `backend/` | FastAPI, PyJWT, bcrypt, psycopg2, confluent-kafka | 8000 |
| Detector | `detector/` | scikit-learn Isolation Forest, NumPy | (no port) |
| Notifier | `notifier/` | Twilio REST API or simulated | (no port) |
| Dashboard | `frontend/` | React, Vite, Recharts, nginx | 3000 |
| Message broker | Kafka (KRaft) | Apache Kafka 3.8 | 9092 |
| Database | PostgreSQL 16 | `db/schema.sql` | 5432 |
| Kafka viewer | Kafka UI | | 8080 |
| Database viewer | Adminer | | 8081 |
| Offline evaluation | `offline/` | Drain3, TF-IDF, K-Means (SCLAD), Isolation Forest | |

## 1. Start everything (GitHub Codespaces)

Use a **4-core** Codespace. Then, in the terminal:

```bash
bash scripts/start.sh
```

The first start builds the images (about 3 to 5 minutes). The script creates `.env` with a random
database password and JWT secret, starts all containers and prints the addresses.

## 2. Create your admin account (first time only)

```bash
docker compose exec backend python -m api.create_admin
```

Enter your name, email, phone with country code (for SMS, e.g. `+919876543210`) and a password.

## 3. Log in and add a machine

1. Open the **Ports** tab, click the globe next to **3000** and log in.
2. The **Live** screen opens. Click **＋ Monitor this device** to add the computer you are browsing from:
   it creates the machine, detects Windows / macOS / Linux and shows the exact commands to run there.
   For the Codespace itself, use **Machines → Add host** (`codespace`) and the command below.

## 4. Start the agent (real data)

In a second terminal in the Codespace:

```bash
pip install -r agent/requirements.txt
python agent/agent.py --server http://localhost:3000 --api-key <KEY> --watch-log logs/backend.log
```

Readings arrive every 2 seconds and are pushed straight to the dashboard over WebSocket, so the gauges
and graphs move in real time. The dashboard recognises **this device** (the machine you are browsing from)
by matching its network address with the agent's, and opens its live view automatically.

The host shows **learning** for 10 minutes (`BASELINE_MINUTES` in `.env`) while it learns what is
normal for that machine. Rules and early warnings work from the first second. After that, the
Isolation Forest scores every reading.

**Monitor your laptop too:** set port 3000 to **Public** (Ports tab → right-click → Port Visibility),
add a host `my-laptop`, copy `agent/agent.py` and `agent/requirements.txt` to the laptop, and run
the agent there with the public address. See `agent/README.md`.

## 5. Where to see everything while it runs

| What | Where |
| --- | --- |
| Dashboard (Live view of this device, Alerts, Machines, Logins, Response, Settings) | port **3000** |
| API docs with "Try it out" | port **8000**, path `/api/docs` |
| Live Kafka messages | port **8080** → Topics → `system-logs` / `auth-logs` → Messages |
| Database tables | port **8081** (Adminer). System PostgreSQL, Server `postgres`, user, password and database from `.env` |
| Service logs | `docker compose logs -f detector notifier backend` |
| Agent output | the terminal where the agent runs |

## 6. Make real anomalies for the demo

All of these create **real** conditions on the machine. Nothing is faked.

| Demo | Command | What you should see |
| --- | --- | --- |
| CPU spike | `python scripts/cpu_load.py --seconds 90` | HIGH CPU alert (rule + ML), red pop-up and beep, SMS, simulated "restart" with the busiest process |
| Memory pressure | `python scripts/memory_load.py --percent 92 --seconds 60` | Memory alert |
| Disk slowly filling | `python scripts/disk_fill.py --mb-per-step 300 --step-seconds 10` | LOW early warning "expected to reach 90 % in about N min" on Early Warnings (only if the disk can get near 90 % within the horizon; lower the `disk` threshold in Settings to demo on a big disk) |
| Brute-force login | `python scripts/failed_logins.py --count 15` or type wrong passwords on the login page | HIGH failed_logins alert on host `dashboard`, IP block (simulated) |
| SSH brute force (Linux laptop) | wrong passwords with `ssh wronguser@laptop` | failed_logins alert on the laptop host (agent run with sudo) |
| Service slow or down | `docker compose stop backend` for 30 s while the agent runs | response time 5000 ms alert (rule), then recovery |

Thresholds can be changed by an admin on **Settings**; the detector picks them up within 30 seconds.

## 7. SMS

`.env`:

```
SMS_MODE=simulated   # message is saved and shown on the Remediation page, not sent
SMS_MODE=twilio      # really sent; also fill TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER
```

Then `docker compose up -d notifier`. One SMS is sent per HIGH alert (repeats of the same problem are
grouped for 10 minutes) to every approved admin with **SMS alerts** switched on in **My Profile**, up
to `SMS_DAILY_LIMIT` per day. Note: a Twilio trial only sends to verified numbers and may not deliver
to Indian numbers; use `simulated` if it does not.

## 8. How detection works

| Step | What happens |
| --- | --- |
| Rules | CPU, memory, disk > 90 %, response > 2000 ms, > 20 error lines/min, > 10 failed logins/min |
| Isolation Forest | One model per host, trained on that host's first `BASELINE_MINUTES` of rule-clean readings. ML flags a reading when the forest says outlier **and** a feature is ≥ 3 σ from normal, or when a feature is ≥ 6 σ from normal (Isolation Forest cannot score values far outside its training range) |
| Login model | Rolling 60 s window per host: failed logins, distinct IPs, distinct usernames |
| Early warning | Straight-line fit over the last 10 min of CPU, memory, disk, error rate; warns when the limit will be crossed within 15 min (R² ≥ 0.6, rising) |
| Severity | Both ML and rule = **HIGH**, one of them = **MEDIUM**, forecast only = **LOW** |
| Explanation | Which rule fired plus the feature furthest from this host's normal, in standard deviations |
| Grouping | Repeats of the same problem on the same host within 10 min update one alert |
| Remediation | HIGH alerts record a simulated restart / clean-up / IP block. Never touches the real machine |

## 9. Offline evaluation on real datasets

See `offline/README.md`. Uses the labelled LogHub **HDFS_v1** dataset (precision, recall, F1,
confusion matrices for SCLAD, Isolation Forest and a rule baseline) and the unlabelled **Linux** log.

## 10. Tests

```bash
pip install -r tests/requirements.txt
python -m pytest tests -q
```

41 tests cover the rules, severity, forecaster, Isolation Forest models, alert grouping, the full
detector flow (learning → CPU incident → grouped HIGH alert → remediation; dashboard brute force →
IP block; rising disk → early warning), the agent's Linux and Windows log parsers, the SMS text and SCLAD.

## Useful commands

```bash
docker compose ps                           # status of every container
docker compose logs -f detector             # watch detections live
docker compose restart detector             # after changing detector code: docker compose up -d --build detector
docker compose down                         # stop (data is kept)
docker compose down -v                      # stop and DELETE all data (database, Kafka, models)
```
