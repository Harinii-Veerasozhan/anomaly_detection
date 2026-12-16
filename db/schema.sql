-- Real-Time Anomaly Detection in IT System Logs
-- PostgreSQL schema. Runs automatically the first time the postgres container starts.
-- To run it again from scratch: docker compose down -v && docker compose up -d

-- ---------------------------------------------------------------
-- Users of the dashboard
-- ---------------------------------------------------------------
CREATE TABLE users (
    id            SERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    phone         TEXT,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'viewer' CHECK (role IN ('admin', 'viewer')),
    approved      BOOLEAN NOT NULL DEFAULT FALSE,
    sms_enabled   BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login    TIMESTAMPTZ,
    last_seen     TIMESTAMPTZ
);
CREATE INDEX idx_users_created_at ON users (created_at DESC);
CREATE INDEX idx_users_last_login ON users (last_login DESC);
CREATE INDEX idx_users_last_seen ON users (last_seen DESC);

-- ---------------------------------------------------------------
-- Monitored machines. Each agent authenticates with its own API key.
-- The 'dashboard' host receives the real login attempts made on the dashboard.
-- ---------------------------------------------------------------
CREATE TABLE hosts (
    id                 SERIAL PRIMARY KEY,
    host_id            TEXT NOT NULL UNIQUE,
    hostname           TEXT,
    os                 TEXT,
    api_key_hash       TEXT UNIQUE,
    baseline_ready     BOOLEAN NOT NULL DEFAULT FALSE,
    baseline_samples   INTEGER NOT NULL DEFAULT 0,
    retrain_requested  BOOLEAN NOT NULL DEFAULT FALSE,
    last_ip            TEXT,
    cpu_count          INTEGER,
    mem_total_gb       REAL,
    boot_time          TIMESTAMPTZ,
    inventory          JSONB,
    inventory_at       TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen          TIMESTAMPTZ
);

INSERT INTO hosts (host_id, hostname, os) VALUES ('dashboard', 'Dashboard login service', 'web');

-- ---------------------------------------------------------------
-- Raw real-time data
-- ---------------------------------------------------------------
CREATE TABLE metrics (
    id             BIGSERIAL PRIMARY KEY,
    host_id        TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts             TIMESTAMPTZ NOT NULL,
    cpu            REAL,
    mem            REAL,
    disk           REAL,
    net_in         REAL,
    net_out        REAL,
    resp_ms        REAL,
    error_count    INTEGER,
    process_count  INTEGER,
    top_process    TEXT,
    disk_read_kbps REAL,
    disk_write_kbps REAL,
    temp_c         REAL,
    battery_percent REAL
);
CREATE INDEX idx_metrics_host_ts ON metrics (host_id, ts DESC);

CREATE TABLE logs (
    id           BIGSERIAL PRIMARY KEY,
    host_id      TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts           TIMESTAMPTZ NOT NULL,
    source       TEXT,
    level        TEXT,
    message      TEXT,
    repeat_count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_logs_host_ts ON logs (host_id, ts DESC);
CREATE INDEX idx_logs_ts ON logs (ts DESC);
CREATE INDEX idx_logs_level_ts ON logs (level, ts DESC);
CREATE INDEX idx_logs_dedupe ON logs (host_id, source, ts DESC);

CREATE TABLE auth_events (
    id         BIGSERIAL PRIMARY KEY,
    event_id   TEXT,
    host_id    TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts         TIMESTAMPTZ NOT NULL,
    username   TEXT,
    source_ip  TEXT,
    success    BOOLEAN NOT NULL,
    source     TEXT
);
CREATE INDEX idx_auth_host_ts ON auth_events (host_id, ts DESC);
CREATE INDEX idx_auth_ts ON auth_events (ts DESC);
CREATE INDEX idx_auth_event_id ON auth_events (event_id) WHERE event_id IS NOT NULL;
CREATE INDEX idx_auth_success_ts ON auth_events (success, ts DESC);

CREATE TABLE metrics_minute (
    host_id        TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    minute         TIMESTAMPTZ NOT NULL,
    cpu_avg        REAL,
    cpu_max        REAL,
    cpu_count      INTEGER NOT NULL DEFAULT 0,
    mem_avg        REAL,
    mem_max        REAL,
    mem_count      INTEGER NOT NULL DEFAULT 0,
    disk_avg       REAL,
    disk_max       REAL,
    disk_count     INTEGER NOT NULL DEFAULT 0,
    net_in_avg     REAL,
    net_in_max     REAL,
    net_in_count   INTEGER NOT NULL DEFAULT 0,
    net_out_avg    REAL,
    net_out_max    REAL,
    net_out_count  INTEGER NOT NULL DEFAULT 0,
    resp_ms_avg    REAL,
    resp_ms_max    REAL,
    error_count_max INTEGER,
    sample_count   INTEGER NOT NULL DEFAULT 1,
    resp_ms_count  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (host_id, minute)
);
CREATE INDEX idx_metrics_minute_time ON metrics_minute (minute DESC);

-- ---------------------------------------------------------------
-- Detection results
-- ---------------------------------------------------------------
CREATE TABLE anomalies (
    id            BIGSERIAL PRIMARY KEY,
    host_id       TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
    log_type      TEXT NOT NULL CHECK (log_type IN ('metrics', 'auth', 'forecast')),
    severity      TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
    ml_flag       BOOLEAN NOT NULL DEFAULT FALSE,
    rule_flag     BOOLEAN NOT NULL DEFAULT FALSE,
    predicted     BOOLEAN NOT NULL DEFAULT FALSE,
    anomaly_type  TEXT NOT NULL,
    top_feature   TEXT,
    z_score       REAL,
    ml_score      REAL,
    explanation   TEXT NOT NULL,
    raw           JSONB
);
CREATE INDEX idx_anomalies_host_ts ON anomalies (host_id, ts DESC);
CREATE INDEX idx_anomalies_ts ON anomalies (ts DESC);
CREATE INDEX idx_anomalies_severity_ts ON anomalies (severity, ts DESC);

CREATE TABLE alerts (
    id            BIGSERIAL PRIMARY KEY,
    anomaly_id    BIGINT REFERENCES anomalies(id) ON DELETE SET NULL,
    host_id       TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    anomaly_type  TEXT NOT NULL,
    severity      TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
    predicted     BOOLEAN NOT NULL DEFAULT FALSE,
    explanation   TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
    first_seen    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen     TIMESTAMPTZ NOT NULL DEFAULT now(),
    repeat_count  INTEGER NOT NULL DEFAULT 1,
    ack_by        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ack_at        TIMESTAMPTZ,
    resolved_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    resolved_at   TIMESTAMPTZ,
    sms_sent      BOOLEAN NOT NULL DEFAULT FALSE,
    remediated    BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX idx_alerts_status ON alerts (status, last_seen DESC);
CREATE INDEX idx_alerts_group ON alerts (host_id, anomaly_type, status);
CREATE INDEX idx_alerts_severity_time ON alerts (severity, last_seen DESC);
CREATE INDEX idx_alerts_last_seen ON alerts (last_seen DESC);

-- ---------------------------------------------------------------
-- Response
-- ---------------------------------------------------------------
CREATE TABLE notifications_log (
    id        BIGSERIAL PRIMARY KEY,
    alert_id  BIGINT REFERENCES alerts(id) ON DELETE SET NULL,
    user_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    channel   TEXT NOT NULL DEFAULT 'sms',
    mode      TEXT NOT NULL,
    phone     TEXT,
    message   TEXT NOT NULL,
    sent_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    success   BOOLEAN NOT NULL,
    error     TEXT
);
CREATE INDEX idx_notifications_log_sent_at ON notifications_log (sent_at DESC);

CREATE TABLE remediation_actions (
    id         BIGSERIAL PRIMARY KEY,
    alert_id   BIGINT REFERENCES alerts(id) ON DELETE SET NULL,
    host_id    TEXT NOT NULL,
    action     TEXT NOT NULL,
    target     TEXT,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now(),
    simulated  BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE INDEX idx_remediation_actions_ts ON remediation_actions (ts DESC);
CREATE INDEX idx_remediation_actions_host ON remediation_actions (host_id, ts DESC);

CREATE TABLE blocked_entities (
    id           BIGSERIAL PRIMARY KEY,
    alert_id     BIGINT REFERENCES alerts(id) ON DELETE SET NULL,
    host_id      TEXT NOT NULL,
    entity_type  TEXT NOT NULL CHECK (entity_type IN ('ip', 'user')),
    value        TEXT NOT NULL,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    simulated    BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE INDEX idx_blocked_entities_ts ON blocked_entities (ts DESC);
CREATE INDEX idx_blocked_entities_host ON blocked_entities (host_id, ts DESC);

CREATE TABLE audit_log (
    id       BIGSERIAL PRIMARY KEY,
    user_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action   TEXT NOT NULL,
    details  TEXT,
    ip       TEXT,
    ts       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_log_user_action ON audit_log (user_id, action);

-- ---------------------------------------------------------------
-- Rule thresholds and detector settings (editable by admins on the dashboard)
-- ---------------------------------------------------------------
CREATE TABLE settings (
    name         TEXT PRIMARY KEY,
    value        REAL NOT NULL,
    description  TEXT
);

INSERT INTO settings (name, value, description) VALUES
    ('cpu',                  90,   'CPU usage above this % is an anomaly'),
    ('mem',                  90,   'Memory usage above this % is an anomaly'),
    ('disk',                 90,   'Disk usage above this % is an anomaly'),
    ('failed_logins',        10,   'More failed logins than this per minute is an anomaly'),
    ('resp_ms',              2000, 'Response time above this many ms is an anomaly'),
    ('error_count',          20,   'More error log lines than this per minute is an anomaly'),
    ('forecast_horizon_min', 15,   'Warn when a metric is predicted to cross its threshold within this many minutes'),
    ('alert_group_minutes',  10,   'Repeats of the same problem on the same host within this window update one alert');

-- ---------------------------------------------------------------
-- Live push: every new or changed alert sends a notification on channel 'new_alert'.
-- The backend forwards it to the dashboard over WebSocket; the notifier sends SMS.
-- ---------------------------------------------------------------
CREATE OR REPLACE FUNCTION notify_alert() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT'
       OR NEW.severity IS DISTINCT FROM OLD.severity
       OR NEW.status IS DISTINCT FROM OLD.status
       OR NEW.repeat_count IS DISTINCT FROM OLD.repeat_count THEN
        PERFORM pg_notify('new_alert', json_build_object(
            'id', NEW.id,
            'op', TG_OP,
            'severity', NEW.severity,
            'old_severity', CASE WHEN TG_OP = 'UPDATE' THEN OLD.severity ELSE NULL END,
            'status', NEW.status
        )::text);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER alerts_notify_new_alert
    AFTER INSERT OR UPDATE ON alerts
    FOR EACH ROW EXECUTE FUNCTION notify_alert();

CREATE OR REPLACE VIEW v_users AS
SELECT name, email, COALESCE(last_seen >= now() - interval '5 minutes', FALSE) AS online,
       last_login, last_seen, created_at
FROM users;

CREATE OR REPLACE VIEW v_logins AS
SELECT ts AS time, username AS who, source_ip AS from_ip,
       CASE WHEN success THEN 'success' ELSE 'failed' END AS result,
       host_id AS machine, source
FROM auth_events
ORDER BY time DESC;

CREATE OR REPLACE VIEW v_alerts AS
SELECT a.last_seen AS time, a.host_id AS machine, a.anomaly_type AS problem, a.severity,
       a.status, a.repeat_count AS repeats, a.explanation
FROM alerts a
ORDER BY time DESC;

CREATE OR REPLACE VIEW v_readings AS
SELECT m.minute AS time, m.host_id AS machine, m.cpu_avg AS cpu, m.mem_avg AS mem,
       m.disk_avg AS disk, m.resp_ms_avg AS resp_ms, m.error_count_max AS error_count,
       m.net_in_avg AS net_in, m.net_out_avg AS net_out
FROM metrics_minute m
ORDER BY time DESC;

CREATE OR REPLACE VIEW v_logs AS
SELECT l.ts AS time, l.host_id AS machine, l.source, l.level, l.message, l.repeat_count
FROM logs l
ORDER BY time DESC;

CREATE OR REPLACE VIEW v_machines AS
SELECT h.host_id AS machine, h.hostname, h.os,
       COALESCE(h.last_seen >= now() - interval '30 seconds', FALSE) AS online,
       h.inventory ->> 'cpu_model' AS cpu_model,
       CASE
           WHEN h.inventory ->> 'ram_total_gb' ~ '^[0-9]+(\.[0-9]+)?$'
           THEN (h.inventory ->> 'ram_total_gb')::REAL
           ELSE NULL
       END AS ram_total_gb,
       h.last_seen
FROM hosts h
WHERE h.host_id <> 'dashboard'
ORDER BY h.last_seen DESC NULLS LAST, h.host_id;

CREATE OR REPLACE VIEW v_actions AS
SELECT r.ts AS time, r.host_id AS machine, r.action, r.target
FROM remediation_actions r
UNION ALL
SELECT b.ts AS time, b.host_id AS machine, 'blocked'::TEXT AS action, b.value AS target
FROM blocked_entities b
UNION ALL
SELECT n.sent_at AS time, COALESCE(a.host_id, 'dashboard') AS machine,
       'SMS'::TEXT AS action, COALESCE(n.phone, n.user_id::TEXT, '-') AS target
FROM notifications_log n
LEFT JOIN alerts a ON a.id = n.alert_id
ORDER BY time DESC;

-- A small, stable read-only surface for people inspecting the database.
CREATE SCHEMA IF NOT EXISTS app;

CREATE OR REPLACE VIEW app.users AS
SELECT u.name, u.email,
       COALESCE(u.last_seen >= now() - interval '5 minutes', FALSE) AS online,
       u.last_login, u.last_seen,
       (SELECT count(*) FROM audit_log a
        WHERE a.user_id = u.id AND a.action = 'login') AS logins,
       u.created_at
FROM users u;

CREATE OR REPLACE VIEW app.logins AS
SELECT e.ts AS time, e.username AS user_email, e.source_ip AS ip,
       CASE WHEN e.success THEN 'success' ELSE 'failed' END AS result,
       e.host_id AS machine, e.source
FROM auth_events e;

CREATE OR REPLACE VIEW app.logs AS
SELECT l.ts AS time, l.host_id AS machine, l.source, l.level, l.message,
       l.repeat_count AS repeats
FROM logs l;

CREATE OR REPLACE VIEW app.alerts AS
SELECT a.first_seen AS time, a.host_id AS machine, a.anomaly_type AS problem,
       a.severity, a.status, a.explanation, a.resolved_at
FROM alerts a;
