# Real-Time Anomaly Detection in IT System Logs Using Streaming Analytics

A monitoring agent on each machine streams **real** system metrics and login attempts through
**Kafka** to a hybrid **Isolation Forest + rules** detector, while inventory and live real log lines
are stored in PostgreSQL and pushed to the dashboard. Every anomaly gets a severity (LOW / MEDIUM / HIGH) and a plain-language explanation. Anomalies are stored in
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
| Monitoring agent | `agent/` | Python, psutil | runs on each monitored machine; streams inventory and real logs |
| Backend API | `backend/` | FastAPI, PyJWT, bcrypt, psycopg2, confluent-kafka | 8000 |
| Detector | `detector/` | scikit-learn Isolation Forest, NumPy | (no port) |
| Notifier | `notifier/` | Twilio REST API or simulated | (no port) |
| Dashboard | `frontend/` | React, Vite, Recharts, nginx | 3000 |
| Message broker | Kafka (KRaft) | Apache Kafka 3.8 | 9092 |
| Database | PostgreSQL 16 | `db/schema.sql` | 5432 |
| Kafka viewer | Kafka UI | | 8080 |
| Database viewer | Adminer | | 8081 |
| Offline evaluation | `offline/` | Drain3, TF-IDF, K-Means (SCLAD), Isolation Forest | |

## 1. Run everything with ONE command

```bash
bash run.sh
```

That single command:

1. creates `.env` with random passwords (first time only),
2. downloads the Python packages (first time only),
3. starts **Kafka, PostgreSQL, backend, detector, notifier, dashboard, Kafka UI and Adminer**
   (and repairs Docker automatically if it was left in a broken state),
4. creates the **bootstrap account** (`admin@demo.com` / `admin`, set in `.env`) if it does not exist,
5. registers this machine as `codespace` in Codespaces or by its sanitized hostname elsewhere, then starts its **monitoring agent in the background**,
6. prints the link for every port.

Stop everything (data is kept): `bash stop.sh`. Watch the agent: `tail -f logs/agent.log`.

Open the dashboard link and log in. The machine learns its normal behaviour for 5 minutes
(`BASELINE_MINUTES` in `.env`); rules and early warnings work immediately.
Sign-up is enabled by default and can be disabled with `ALLOW_SIGNUP=false`. Every logged-in
account has access to all pages and actions.

**Add your laptop:** open the dashboard on the laptop and click **＋ Monitor this device**. It shows
the exact commands for Windows, macOS or Linux, with the key already filled in.

## 2. Where to see everything while it runs

| What | Where |
| --- | --- |
| Dashboard (Dashboard, Alerts, Reports, Settings) | port **3000** |
| Current machine's inventory, live metrics, processes and logs | dashboard **Dashboard** view |
| API docs with "Try it out" | port **8000**, path `/api/docs` |
| Live Kafka messages | port **8080** → Topics → `system-logs` / `auth-logs` → Messages |
| Database tables | port **8081** (Adminer). System PostgreSQL, Server `postgres`, user, password and database from `.env` |
| Service logs | `docker compose logs -f detector notifier backend` |
| Agent output | the terminal where the agent runs |

Reports are date-filtered and include severity summaries, resource and event charts, searchable
tables, and CSV export. Raw metrics are retained for 24 hours, per-minute aggregates for 90 days,
INFO/DEBUG logs for 24 hours, and WARNING/ERROR/CRITICAL logs for 30 days.

## 3. Make real anomalies for the demo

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

## 4. SMS

`.env`:

```
SMS_MODE=simulated   # message is saved and shown on the Remediation page, not sent
SMS_MODE=twilio      # really sent; also fill TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER
```

Then `docker compose up -d notifier`. One SMS is sent per HIGH alert (repeats of the same problem are
grouped for 10 minutes) to every user with **SMS alerts** switched on in **My Profile**, up
to `SMS_DAILY_LIMIT` per day. Note: a Twilio trial only sends to verified numbers and may not deliver
to Indian numbers; use `simulated` if it does not.

## 5. How detection works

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

## 6. Offline evaluation on real datasets

See `offline/README.md`. Uses the labelled LogHub **HDFS_v1** dataset (precision, recall, F1,
confusion matrices for SCLAD, Isolation Forest and a rule baseline) and the unlabelled **Linux** log.

## 7. Tests

```bash
pip install -r tests/requirements.txt
python -m pytest tests -q
```

47 tests cover the rules, severity, forecaster, Isolation Forest models, alert grouping, the full
detector flow (learning → CPU incident → grouped HIGH alert → remediation; dashboard brute force →
IP block; rising disk → early warning), the agent's Linux and Windows log parsers and system inventory,
real log batching, the SMS text and SCLAD.

## 8. Where the data is stored

Everything is saved in **PostgreSQL** (Adminer on port 8081 is only a viewer for it):

| What happens | Table |
| --- | --- |
| Accounts and their login activity | `users`, `audit_log` |
| Any login attempt on the dashboard or a monitored machine | `auth_events`, `audit_log` |
| Every agent reading (every 2 s) | `metrics` |
| Agent system details and latest inventory time | `hosts.inventory`, `hosts.inventory_at` |
| Real system, watched-file, journal and container log lines (2-day retention) | `logs` |
| Every detection | `anomalies` |
| Grouped problem shown on the dashboard, acknowledge / resolve | `alerts` |
| SMS sent or simulated | `notifications_log` |
| Simulated restart / IP block | `remediation_actions`, `blocked_entities` |
| Machines and their keys | `hosts` |
| Thresholds | `settings` |

## Useful commands

```bash
docker compose ps                           # status of every container
docker compose logs -f detector             # watch detections live
docker compose restart detector             # after changing detector code: docker compose up -d --build detector
docker compose down                         # stop (data is kept)
docker compose down -v                      # stop and DELETE all data (database, Kafka, models)
```
