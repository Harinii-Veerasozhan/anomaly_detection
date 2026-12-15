# Real-Time Anomaly Detection in IT System Logs – Final Project Design

Nov 26, 2026 · @EGSPEC

## 1. Project summary

This project installs a small monitoring agent on any Linux or Windows machine. The agent reads that machine's real system metrics and logs and streams them through Kafka to a hybrid ML and rules detector. The detector flags anomalies within seconds, warns before a problem happens, explains every alert, and notifies the logged-in administrator with a dashboard alert and, for HIGH problems, an SMS.

**What changed from the earlier draft**

| Area | Earlier draft | Final design |
| --- | --- | --- |
| Data source | Synthetic producers only | Real monitoring agent on each host and real dashboard logins. No synthetic data; demo anomalies are created for real (CPU load, failed logins, disk fill) |
| Prediction | Detects anomalies after they happen | Adds an early-warning forecast (e.g. "disk full in about 40 min") |
| Severity | LOW was listed but never produced | LOW now means an early warning or a weak ML-only signal |
| Alerts | Console and Slack | Dashboard alert for every anomaly, SMS for HIGH only, with a cooldown so the admin is not spammed |
| Access | Open dashboard | Login with roles (Admin, Viewer); each user stores their alert contacts |
| Hosts | One simulated server | Many machines, each registered with a host ID and API key |
| Alert handling | None | Acknowledge and resolve alerts from the dashboard |

## 2. Objectives

1. Collect real metrics and logs from any machine where the agent is installed, as a continuous stream.
2. Detect anomalies in real time with a hybrid of Isolation Forest and rule-based checks.
3. Predict likely problems a few minutes ahead using short-term trend forecasting.
4. Grade every anomaly LOW, MEDIUM or HIGH and explain it in plain language.
5. Store every anomaly in PostgreSQL and notify the right user through a dashboard alert and SMS.
6. Protect the dashboard with login and roles, and let admins acknowledge and resolve alerts.
7. Demonstrate a safe, simulated remediation action for HIGH anomalies.
8. Evaluate detection quality offline on real public datasets (LogHub HDFS and Linux).

## 3. Architecture and data flow

Data moves in one direction: agent → Kafka → detector → PostgreSQL → dashboard and notifiers.

1. **Agent (on each monitored machine):** collects metrics every 5 seconds and new log lines as they appear, tags them with `host_id`, and sends them over HTTPS to the backend's /ingest endpoint, which publishes them to Kafka. This works from any network, including into a Codespace.
2. **Kafka:** topics `system-logs` and `auth-logs`. Only real data is published: agent readings (sent over HTTPS to the backend's `/api/ingest`) and real dashboard login attempts.
3. **Detector service:** consumes all topics, runs Isolation Forest, rules and the early-warning forecaster, then assigns severity and an explanation.
4. **PostgreSQL:** stores anomalies, alerts, hosts, users and remediation records.
5. **Notifier service:** picks up new alerts, applies cooldown, and sends an SMS for HIGH alerts to each admin who has SMS switched on.
6. **Remediation engine (simulated):** records restart or block actions for HIGH anomalies.
7. **React dashboard and FastAPI backend:** login page, live view, pop-up alerts, host management.
8. **Offline pipeline:** preprocessing, SCLAD, evaluation scripts. Not part of the live loop.

| Layer | Components |
| --- | --- |
| Data sources | Monitoring agent (real), dashboard login attempts (real), HDFS and Linux datasets (offline) |
| Ingestion | Apache Kafka (KRaft mode or with Zookeeper) |
| Processing | Isolation Forest (system), Isolation Forest (auth), rule engine, trend forecaster, severity logic, explainability |
| Response | Dashboard alerts (WebSocket) and SMS notifier, simulated remediation |
| Storage | PostgreSQL |
| Presentation | React frontend with login, FastAPI backend |
| Offline | Preprocessing, SCLAD, evaluation, pytest |

## 3a. Frontend, backend and database

The app is split into three parts: a React frontend, a FastAPI backend in Python, and a PostgreSQL database. The ML code is in Python too, so the backend and the detector share models and code.

| Part | Technology | Job | Port |
| --- | --- | --- | --- |
| Frontend | React (Vite), Tailwind CSS, Recharts, React Router, Axios | Login and sign-up pages, dashboard, charts, alert pop-ups, settings | 3000 |
| Backend API | FastAPI, Uvicorn, psycopg2, PyJWT, bcrypt, confluent-kafka | REST API for the frontend, WebSocket that pushes new alerts live, authenticated-user checks | 8000 |
| Detector service | Python, confluent-kafka, scikit-learn | Reads Kafka, runs Isolation Forest, rules and forecaster, writes anomalies | none |
| Notifier service | Python, Twilio SDK | Sends SMS for HIGH alerts, with cooldown and daily limit | none |
| Database | PostgreSQL 16 | Stores everything (tables in section 10) | 5432 |
| Message broker | Apache Kafka | Carries logs from agents to the detector | 9092 |

**How a live alert reaches the screen**

1. The agent sends a record to Kafka.
2. The detector flags it and inserts rows in `anomalies` and `alerts`.
3. The backend sees the new alert (PostgreSQL LISTEN/NOTIFY) and pushes it over the WebSocket `/ws/alerts`.
4. The React app shows a toast and updates the red alert bar immediately, with no page refresh.
5. At the same time, if the alert is HIGH, the notifier sends an SMS.

**Main API endpoints**

| Method and path | Purpose | Who |
| --- | --- | --- |
| POST /auth/signup, POST /auth/login, GET /auth/me | Sign up, log in (returns JWT), current user | Everyone |
| GET /hosts, POST /hosts | List machines; register a machine and get its API key | All; Admin |
| GET /metrics/{host\_id}?minutes=30 | Recent metrics for live graphs | All |
| GET /anomalies?severity=&host=&from= | Anomaly list with filters | All |
| GET /alerts?status=open, POST /alerts/{id}/ack, POST /alerts/{id}/resolve | Alerts and actions | All; Admin |
| GET /predictions | Early warnings | All |
| GET /remediation, GET /blocked | Simulated actions | Admin |
| GET/PUT /settings/thresholds | Rule thresholds | Admin |
| GET /users?pending=true, POST /users/{id}/approve | Approve new users | Admin |
| GET/PUT /users/me/notifications | My alert channels | Each user |
| WS /ws/alerts | Live alert push | Logged-in users |

**Project folder layout**

```
anomaly_detection/
  agent/        agent.py (real metrics, logins, errors), README.md
  backend/      api/ main.py, routers/ (auth, users, hosts + /ingest, data), live.py (WebSocket), create_admin.py
  detector/     detector/ main.py, models.py, rules.py, forecaster.py, severity.py, grouping.py, explain.py, store.py
  notifier/     notifier/ main.py, messages.py (twilio or simulated SMS)
  frontend/     React app: src/pages, src/components, nginx.conf
  db/           schema.sql
  offline/      hdfs_preprocess.py, sclad.py, evaluate.py, linux_analysis.py, datasets/ (not in git)
  scripts/      start.sh, cpu_load.py, memory_load.py, disk_fill.py, failed_logins.py
  tests/        41 pytest tests
  docker-compose.yml, .env.example, .devcontainer/
```

## 3b. Where to view everything while it is running

After `docker compose up -d`, open these in a browser on the server machine. Use the server's IP instead of localhost from another computer.

| What you want to see | Where | Shows |
| --- | --- | --- |
| Main dashboard | http://localhost:3000 | Login, live alerts, hosts, graphs, early warnings, settings |
| Backend API docs | http://localhost:8000/api/docs | Every endpoint, with a "Try it out" button (built into FastAPI) |
| Kafka messages | http://localhost:8080 (Kafka UI container) | Topics, live records from each agent, consumer lag |
| Database tables | http://localhost:8081 (Adminer container; log in with System PostgreSQL, Server postgres). Or the PostgreSQL extension in VS Code. | users, hosts, anomalies, alerts and every other table |
| Service logs | Terminal: `docker compose logs -f detector notifier backend` | Each record checked, alerts raised, messages sent, errors |
| Agent status | Terminal on the monitored machine | What it collects and sends every 5 seconds |
| Notifications | Your phone | SMS for HIGH alerts |
| Offline results | `offline/results/` | Confusion matrices, F1 scores, elbow plot (PNG files) |

For the viva, keep four windows open: the dashboard, Kafka UI, Adminer and the detector log. Then examiners can follow one anomaly from the agent through Kafka and the database to the screen and the phone.

## 4. Monitoring agent: watching real systems

The agent is one Python script (`agent.py`) that runs on any machine you want to watch. It is what makes the project work "wherever it is installed".

| Data | Linux source | Windows source | Python library |
| --- | --- | --- | --- |
| CPU, memory, disk, network | /proc via psutil | psutil | psutil |
| Failed and successful logins | /var/log/auth.log or journalctl (sshd) | Security Event Log, event IDs 4625 (failed) and 4624 (success) | file tailing / pywin32 |
| Errors and warnings | /var/log/syslog or journalctl -p err | System and Application Event Logs | systemd-journal reader / pywin32 |
| Response time | HTTP check of a configured URL | Same | requests |
| Top processes | psutil | psutil | psutil |

**How it works**

- Every 5 seconds it builds one `system-logs` record: cpu, mem, disk, net\_in, net\_out, failed\_logins, resp\_ms, error\_count.
- Each new login line becomes one `auth-logs` record: username, source\_ip, success.
- It sends `host_id` and an API key with every record, so the detector knows which machine it came from.
- If the server is unreachable, it buffers records in a local file and resends them later.
- Install: `pip install -r agent-requirements.txt`, then `python agent.py --server https://<your-codespace>-8000.app.github.dev --host-id lab-pc-01 --api-key <key>`. Optionally run it as a systemd service (Linux) or a scheduled task (Windows).
- Reading auth logs needs admin or root rights. Document this in the setup guide.

**Per-host baseline.** Every machine is different. When a new host connects, the detector watches it for BASELINE\_MINUTES (default 10) and trains that host's Isolation Forest only on readings that break no rule. Rules and early warnings work from the first second. For the viva, real anomalies are created with the scripts in scripts/ (CPU load, memory load, slow disk fill, failed logins).

## 5. Detection and early warning

Three live checks run on every record. A fourth model, SCLAD, runs offline only.

| Model | Type | What it checks | Runs |
| --- | --- | --- | --- |
| Isolation Forest (system) | Unsupervised ML | cpu, mem, disk, failed\_logins, resp\_ms, error\_count together | Live, one model per host |
| Isolation Forest (auth) | Unsupervised ML | Failed attempts, distinct IPs, distinct usernames per rolling minute | Live |
| Rule engine | Fixed thresholds | CPU > 90%, memory > 90%, disk > 90%, failed logins > 10/min, response > 2000 ms, errors > 20/min | Live |
| Early-warning forecaster | Trend forecasting | Fits a line (or Holt's linear trend) to the last 10 minutes of each metric and estimates when it will cross its rule threshold | Live |
| SCLAD | Statistical clustering | Drain3 templates → TF-IDF → K-Means (elbow) → flag entries beyond k = 3 standard deviations | Offline |

**Early warning ("will an anomaly come?")**

- Every 30 seconds, for CPU, memory, disk and error rate, the forecaster fits a trend to the last 10 minutes.
- If the trend will cross the threshold within the next 15 minutes, it raises a LOW "predicted" alert. Example: *Disk on lab-pc-01 at 82% and rising 0.2% per minute. Expected to reach 90% in about 40 minutes.*
- If the metric then actually crosses, the alert is upgraded to MEDIUM or HIGH.
- This is honest short-term forecasting, not guaranteed prediction. Present it that way in the viva.

**Explanation.** For every anomaly, the system reports the feature that deviates most from that host's training average, in standard deviations. Example: *failed\_logins = 34, which is 8.1 standard deviations above normal.*

**ML flag rule.** A reading is flagged by the model when the Isolation Forest calls it an outlier and a feature is at least 3 standard deviations from that host's normal, or when a feature is at least 6 standard deviations away. The second condition is needed because Isolation Forest cannot score values far outside the range it saw while learning. Each feature has a minimum standard deviation so near-constant values (like disk usage) do not produce huge scores from tiny changes.

**Why these models.** Isolation Forest and rules are fast, need no GPU and suit streaming. SCLAD comes from Horváth et al., "Anomaly Detection Algorithms for Real-Time Log Data Analysis at Scale," IEEE Access, 2025. The paper's other methods (LMLAD, LCCLAD, CAELAD) need a GPU, a vector database or LLM training, so they are left for future work.

## 6. Severity logic

The earlier rule produced only MEDIUM and HIGH. The final rule defines all three levels.

| Severity | When | Action |
| --- | --- | --- |
| HIGH | Isolation Forest and the rule engine both flag it | Red dashboard alert and SMS; simulated remediation |
| MEDIUM | Only one of the two flags it | Orange dashboard alert only |
| LOW | Early-warning forecast, or a weak ML-only score just past the cut-off | Shown on dashboard only |
| Normal | Neither flags it | Stored as a metric, no alert |

**Cooldown and grouping.** The same host and the same anomaly type will not send another SMS for 10 minutes. Repeats are counted on the existing alert instead. Without this, one CPU spike would send hundreds of SMS messages.

## 7. Alerts and notifications

Alerts use two channels: a dashboard alert for every anomaly, and an SMS for HIGH anomalies only. Telegram and Slack are not used.

| Severity | Dashboard alert | SMS |
| --- | --- | --- |
| HIGH | Red pop-up with a beep, red alert bar at the top, stays until acknowledged | Yes, to every admin who has SMS switched on |
| MEDIUM | Orange pop-up and alert bar entry | No |
| LOW (early warning) | Yellow entry on the Early Warnings page and the bell icon | No |

**Dashboard alert: how it works**

- The detector saves the alert, and the backend pushes it to every open dashboard over the WebSocket `/ws/alerts` within 1 to 2 seconds.
- A pop-up (toast) appears on whatever page the user is on. HIGH alerts also play a short beep.
- A bell icon at the top right shows the number of unacknowledged alerts. Clicking it opens the list.
- The browser tab title changes to show the count, for example "(3) Anomaly Monitor".
- Optional: a browser notification (Notification API) so the alert appears even when the tab is in the background. The user must allow notifications once.
- The alert stays until an admin clicks **Acknowledge**, then **Resolve**. Both actions are saved with the admin's name and time.
- It is free and works on Codespaces with no extra setup.

**SMS: how it works**

- Use Twilio. Sign up, verify your own phone number, and put the Account SID, Auth Token and sender number in a `.env` file. Never commit this file to GitHub.
- The notifier calls Twilio's API over HTTPS, which works from Codespaces.
- SMS is sent for HIGH alerts only, with a 10-minute cooldown per host and anomaly type, and a daily limit (for example 20 SMS) so trial credit is not used up.
- Every attempt is logged in `notifications_log` with success or error, and shown on the dashboard.
- Example message: `[HIGH] lab-pc-01: 34 failed logins/min from 10.0.0.45. IP blocked (simulated). Check dashboard.`

**SMS risk to test in week one.** A Twilio trial sends only to verified numbers and adds a trial prefix to each message. Twilio's current trial guide mentions verified US numbers, so delivery to an Indian number from a trial account may not work. Test it early. If it fails, the fallbacks are:

1. An Indian SMS provider such as Fast2SMS or MSG91. These normally require DLT registration for business sending, so check what they allow for a student test account.
2. **SMS simulation mode**: the notifier writes the exact SMS text to `notifications_log` and shows it on the dashboard, clearly labelled "simulated SMS". This matches how remediation is already simulated.

Write the notifier with one `send_sms(user, message)` function behind a setting `SMS_MODE = twilio | simulated`, so switching takes one line.

## 8. Login and sign-up

Yes, add a login page. The dashboard shows server names, IP addresses and usernames, so it should not be open to anyone on the network. Login also tells the system whom to notify and where.

**Sign-up collects:** full name, email, phone number (for SMS), password (minimum 4 characters), and whether they want SMS alerts. Sign-up is enabled by default and can be disabled with `ALLOW_SIGNUP=false`.

**Rules**

- The bootstrap account is created during setup from `ADMIN_EMAIL` and `ADMIN_PASSWORD`; existing account passwords are never reset by bootstrap.
- Every logged-in user can access all pages and actions. Legacy `role` and `approved` columns remain in the database but are not used for authorization.
- Existing accounts are approved by migration; new sign-ups are immediately usable.
- Passwords are hashed with bcrypt, never stored as plain text.
- JWT sessions expire after `JWT_EXPIRE_MINUTES` (120 minutes by default).
- `last_seen` is refreshed at most once per minute; users seen within five minutes are online.
- Every login, failed login and alert acknowledgement is written to an audit log. Failed logins to the dashboard itself can also feed the auth detector, which makes a nice demo.

**Implementation.** The React login form calls `POST /auth/login`. FastAPI checks the bcrypt hash in the `users` table and returns a JWT token. The frontend sends it with every request; authenticated-user checks protect all application APIs.

## 9. Dashboard pages

The dashboard refreshes every 5 seconds. A red alert bar at the top of every page shows unacknowledged HIGH and MEDIUM alerts, and a toast pops up when a new one arrives.

| Page | Shows | Who |
| --- | --- | --- |
| Login / Sign-up | Login form and configurable sign-up form | Everyone |
| Overview | KPIs (hosts online, anomalies today, open HIGH alerts), severity chart, anomalies over time | All users |
| Live Alerts | Alert table with host, time, severity, explanation; Acknowledge and Resolve buttons | All users |
| Hosts | Each machine's status (online, offline, learning), last seen time, live CPU and memory graphs | All users |
| Early Warnings | Predicted problems with estimated time to threshold | All users |
| Auth Activity | Failed logins by user and IP, blocked entities | All users |
| Remediation | Recorded remediation actions, blocks and SMS log | All users |
| Data | Searchable tables and CSV downloads for users, logins, alerts, readings, logs, machines and actions | All users |
| Settings | Thresholds, user profiles and audit log | All users |
| My Profile | Phone number, SMS alerts on or off | Each user |

## 10. Database schema (PostgreSQL)

| Table | Key columns |
| --- | --- |
| users | id, name, email, phone, password\_hash, role (legacy), approved (legacy), created\_at, last\_login, last\_seen |
| notification\_prefs | user\_id, sms\_enabled, min\_severity (default HIGH), daily\_limit |
| hosts | id, host\_id, hostname, os, api\_key\_hash, status, last\_seen, baseline\_ready |
| metrics | id, host\_id, ts, cpu, mem, disk, net\_in, net\_out, failed\_logins, resp\_ms, error\_count (keep 7 days) |
| anomalies | id, host\_id, ts, log\_type, severity, ml\_flag, rule\_flag, predicted, top\_feature, z\_score, explanation, raw\_json |
| alerts | id, anomaly\_id, status (open, acknowledged, resolved), ack\_by, ack\_at, repeat\_count |
| notifications\_log | id, alert\_id, user\_id, channel, sent\_at, success, error |
| remediation\_actions | id, anomaly\_id, host\_id, action, ts (simulated) |
| blocked\_entities | id, anomaly\_id, entity\_type (ip, user), value, ts (simulated) |
| audit\_log | id, user\_id, action, ts, details |

The database also exposes the read-friendly views `v_users`, `v_logins`, `v_alerts`, `v_readings`, `v_logs`, `v_machines` and `v_actions`.

## 11. Software and hardware requirements

**Software**

| Category | Software |
| --- | --- |
| Language | Python 3.12 |
| Streaming | Apache Kafka, confluent-kafka |
| Agent | psutil, requests, pywin32 (Windows only), systemd journal reader (Linux, optional) |
| Machine learning | scikit-learn, NumPy, Pandas, Joblib, Drain3, Matplotlib, statsmodels (Holt's trend, optional) |
| Database | PostgreSQL, psycopg2-binary |
| Dashboard and login | React (Vite), Tailwind CSS, Recharts; FastAPI, Uvicorn, psycopg2, PyJWT, bcrypt; Kafka UI and Adminer for monitoring (pgAdmin dropped: blank page behind the Codespaces proxy) |
| Notifications | Twilio SDK (SMS); dashboard alerts use FastAPI WebSocket and react-hot-toast |
| Containers | Docker and Docker Compose for Kafka, PostgreSQL, detector, notifier and dashboard. The agent runs directly on each monitored machine. |
| Testing | pytest, smoke-test script |
| Development | Git, GitHub, VS Code or GitHub Codespaces |

**Hardware**

| Item | Server (runs the stack) minimum | Server recommended | Monitored machine (agent only) |
| --- | --- | --- | --- |
| Processor | 2 cores | 4 cores | Any |
| RAM | 8 GB | 16 GB | 50 to 100 MB free |
| Storage | 10 GB free on SSD | 20 GB free on SSD | Under 100 MB |
| GPU | Not required | Not required | Not required |
| Network | Same LAN or internet access to the server | Stable broadband | Must reach the Kafka port |

A 2-core Codespace was too slow and Kafka took about 100 seconds to start, so 4 cores are recommended for the server.

## 12. Evaluation and honest limitations

**Metrics:** precision, recall, F1 and confusion matrix for each detector, plus alert latency (time from log line to dashboard), which should be under 5 seconds.

**Evaluation plan**

- Offline: HDFS\_v1 from LogHub with `anomaly_label.csv` for SCLAD and Isolation Forest. This file still needs to be added.
- Offline: Linux auth logs from LogHub for the auth detector.
- Live: create real anomalies on a monitored machine with scripts/cpu\_load.py, memory\_load.py, disk\_fill.py and failed\_logins.py (or wrong SSH passwords). Count how many were caught and how early the forecaster warned.

**Limitations**

- Accuracy numbers come only from the offline run on real LogHub HDFS\_v1 labels. Report the numbers from your own run and how many log lines were used.
- Early warnings only detect steady trends. Sudden spikes cannot be forecast.
- SCLAD is offline only.
- Remediation is simulated and never touches real systems.
- SMS depends on a third-party gateway and may cost money after the trial.

## 13. Build plan and demo script

**Build order** (each step works on its own before the next starts)

1. Keep the existing pipeline running: producers → Kafka → detector → PostgreSQL. Add Kafka UI and Adminer to Docker Compose.
2. Build the FastAPI backend (login, hosts, anomalies, alerts, WebSocket) and the React frontend pages. The existing Streamlit code can stay as an internal debug view until React is ready.
3. Write `agent.py` with psutil metrics; test it on your own laptop.
4. Add log reading to the agent: auth.log or journalctl on Linux, Event Log 4625 on Windows.
5. Add the hosts table, API keys and per-host baseline training.
6. Add the early-warning forecaster and the LOW severity.
7. Add users, login, sign-up approval and roles.
8. Add alerts: dashboard pop-up, bell icon and alert bar first, then Twilio SMS (or simulated SMS) with cooldown.
9. Add Acknowledge and Resolve on the alerts page.
10. Add HDFS labels and run the real offline evaluation.
11. Write tests, update Docker Compose, record a backup demo video.

**Viva demo (about 5 minutes)**

1. Log in as admin. Show the overview with two hosts online: your laptop and the Codespace, both running the real agent.
2. Run a CPU stress script on the laptop. A LOW early warning appears, then a HIGH alert. A red pop-up appears on the dashboard and the phone receives the SMS.
3. Type a wrong password several times over SSH or at the Windows login. The auth detector raises an alert, and a simulated IP block appears.
4. Acknowledge the alert on the dashboard and show the notification log and audit log.
5. Show the offline evaluation results: confusion matrices and F1 on HDFS.

## 14. Future work

- Add a deep-learning comparison model such as CAELAD.
- Add application logs (Nginx, Apache) and network flow logs.
- Connect real, approved remediation (for example restarting a service through an allow-list).
- Package the agent as a Windows installer and a Linux .deb.
- Move to managed Kafka and PostgreSQL for larger volumes.

## 15. Build it on GitHub Codespaces (step by step, with prompts)

**Status (13 Dec 2026): superseded.** The complete code was written directly and delivered as a project zip, with no simulator (real data only). Follow the README in the zip instead of these prompts. They are kept here for reference only.

Everything runs in a GitHub Codespace, so your laptop only needs a browser. You build the project in 10 phases. Each phase has one prompt to paste into your AI coding assistant inside the Codespace (GitHub Copilot Chat in Agent mode, or Claude Code in the terminal).

### A. One-time setup

1. Apply for the **GitHub Student Developer Pack** with your college email or ID. It usually gives GitHub Pro (180 Codespaces core hours a month instead of 120) and free Copilot.
2. On GitHub, click **New repository**. Name it `anomaly-detection`, make it Private, tick "Add a README", and choose the Python `.gitignore`.
3. In the repo, click **Code → Codespaces → … → New with options**. Choose the **4-core** machine and click **Create codespace**.
4. In GitHub **Settings → Codespaces**, raise the idle timeout (for example to 60 minutes) so it does not stop while you read code.
5. Export this doc as Markdown and save it in the repo as `docs/DESIGN.md`. Every prompt below tells the assistant to follow it.
6. If you already have code from the earlier version, copy it into a folder called `old/` so the assistant can reuse it.

### B. Daily routine

1. Open github.com/codespaces and start your codespace.
2. Paste the next phase's prompt. Read what it changed, then run the check it gives you.
3. Save your work to GitHub after every phase:

```
git add .
git commit -m "Phase N: short description"
git push
```

4. Stop the codespace when you finish (**Codespaces → Stop**) to save free hours.

### C. The prompts (paste one per phase, in order)

**Phase 1: Codespace and infrastructure**

```
Read docs/DESIGN.md. Set up the infrastructure only.
1. Create .devcontainer/devcontainer.json: Python 3.12, Node 20, the docker-in-docker feature, hostRequirements cpus 4, and forwardPorts 3000, 8000, 8080, 8081, 5432.
2. Create docker-compose.yml with: Kafka in KRaft mode (single node, no Zookeeper, heap limited to 512 MB), PostgreSQL 16 with a named volume and port 5432:5432, Kafka UI on port 8080, and Adminer on port 8081. Add healthchecks.
3. Create .env.example with every setting (database URL, Kafka address, JWT secret, SMS_MODE=simulated, Twilio keys left empty). Add .env to .gitignore.
4. Create the empty folder structure from section 3a of the design.
Then run docker compose up -d and show me that Kafka UI and Adminer open. Do not write application code yet.
```

**Phase 2: Database**

```
Read docs/DESIGN.md section 10. Create db/schema.sql with every table listed, with primary keys, foreign keys, indexes on host_id and ts, and a NOTIFY trigger on the alerts table that sends the new alert id on channel 'new_alert'. Make PostgreSQL run schema.sql automatically on first start through docker-compose. Create an account setup command that asks for name, email, phone and password and inserts a ready-to-use account with a bcrypt hash. Run it and show me the tables in Adminer.
```

**Phase 3: Simulator**

```
Read docs/DESIGN.md. In simulator/, create producer.py (system metrics) and auth_producer.py (login events) that publish JSON to Kafka topics system-logs and auth-logs, using the fields in section 4 plus host_id 'sim-server-01'. Normal values most of the time, and a command-line flag --inject cpu|mem|disk|logins|errors to send a burst of anomalies. Reuse code from old/ if it exists. Show me the messages arriving in Kafka UI.
```

**Phase 4: Backend API**

```
Read docs/DESIGN.md sections 3a, 8 and 10. In backend/, build a FastAPI app with SQLAlchemy:
- JWT login and sign-up (bcrypt). New sign-ups are ready to use immediately.
- All endpoints in the 'Main API endpoints' table, protected by login; all logged-in users have equal access.
- POST /ingest: agents send records with header X-API-Key. Check the key against hosts.api_key_hash, then publish the record to the right Kafka topic.
- WebSocket /ws/alerts: LISTEN on PostgreSQL channel 'new_alert' and push each new alert to connected logged-in users.
- CORS for the frontend.
Add it to docker-compose on port 8000. Show me /docs working and test login with the admin from Phase 2.
```

**Phase 5: Detector**

```
Read docs/DESIGN.md sections 5 and 6. In detector/, build a Kafka consumer service that:
- Trains one Isolation Forest per host after a learning phase (configurable, default 30 minutes; 2 minutes in DEMO mode) and saves it with joblib. Also an auth Isolation Forest on rolling one-minute features.
- Runs the rule engine with thresholds from the settings table.
- Runs the early-warning forecaster (linear trend over the last 10 minutes, warn if a threshold will be crossed within 15 minutes).
- Assigns HIGH, MEDIUM or LOW exactly as in section 6, and writes the explanation (top feature and z-score).
- Inserts into anomalies and alerts, groups repeats within 10 minutes, and writes simulated remediation_actions or blocked_entities for HIGH.
Put each part in its own file (rules.py, forecaster.py, severity.py). Add it to docker-compose. Run the simulator with --inject cpu and show me the alert rows in Adminer.
```

**Phase 6: SMS notifier**

```
Read docs/DESIGN.md section 7. In notifier/, build a service that receives new alerts (LISTEN 'new_alert'). For HIGH alerts, send an SMS to every user with sms_enabled=true, using send_sms(user, message) in sms.py. SMS_MODE=twilio uses the Twilio SDK with keys from .env; SMS_MODE=simulated only logs the message. Apply a 10-minute cooldown per host and anomaly type and a daily limit. Log every attempt in notifications_log. Keep messages under 160 characters, like the example in section 7. Add it to docker-compose and test in simulated mode.
```

**Phase 7: Frontend**

```
Read docs/DESIGN.md sections 7, 8 and 9. In frontend/, build a React app with Vite, Tailwind CSS, React Router, Axios and Recharts:
- Login and sign-up pages, with the JWT stored in memory and sessionStorage.
- All pages in section 9, hiding admin pages from Viewers.
- Connect to /ws/alerts. On a new alert show a react-hot-toast (red with a beep for HIGH, orange for MEDIUM), update the bell icon count and the tab title, and show the red alert bar until it is acknowledged.
- Acknowledge and Resolve buttons on alerts.
- Read the API address from an environment variable so it works with the Codespaces port URL.
Clean, simple design. Add it to docker-compose on port 3000. Show me the full flow: log in, inject an anomaly, see the pop-up.
```

**Phase 8: Monitoring agent**

```
Read docs/DESIGN.md section 4. In agent/, write agent.py, using only psutil and requests, that runs on Linux or Windows. Every 5 seconds it sends system metrics, and it sends new login events (Linux: /var/log/auth.log or journalctl; Windows: Security log events 4625 and 4624 via pywin32 if installed). It sends them with HTTPS POST to <server>/ingest with the X-API-Key header. Arguments: --server, --host-id, --api-key. Buffer records to a local file if the server is unreachable. Write agent/README.md explaining how to run it on a laptop against the Codespaces URL (port 8000 set to Public). Test it inside the codespace.
```

**Phase 9: Offline evaluation**

```
Read docs/DESIGN.md sections 5 and 12. In offline/, write the HDFS and Linux preprocessing scripts, sclad.py (Drain3 → TF-IDF → K-Means with elbow plot → flag beyond k=3 standard deviations), and evaluate.py, which reports precision, recall, F1 and confusion matrices for SCLAD and Isolation Forest using HDFS anomaly_label.csv. Save plots and a results.md to offline/results/. Reuse old/ code if it exists.
```

**Phase 10: Tests and documentation**

```
Add pytest tests for rules.py, severity.py, forecaster.py, the auth endpoints and the cooldown logic, plus scripts/smoke_test.sh, which starts everything, injects one anomaly of each type and checks that the alerts appear. Update README.md with: what the project is, the architecture, how to start it in Codespaces, every URL from section 3b, how to run the agent on a laptop, and how to switch SMS_MODE. Run all tests.
```

### D. Tips

- If the assistant goes wrong, say exactly what is broken and paste the error. Do not start the phase again.
- Never paste real Twilio keys or passwords into a prompt. Put them only in `.env`.
- Understand each file before you move on. Examiners will ask you to explain the code.
