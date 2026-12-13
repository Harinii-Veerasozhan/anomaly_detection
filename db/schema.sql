CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Admin', 'Viewer')),
    approved BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notification_prefs (
    user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    sms_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    min_severity TEXT NOT NULL DEFAULT 'HIGH'
        CHECK (min_severity IN ('LOW', 'MEDIUM', 'HIGH')),
    daily_limit INTEGER NOT NULL DEFAULT 20 CHECK (daily_limit >= 0)
);

CREATE TABLE IF NOT EXISTS hosts (
    id BIGSERIAL PRIMARY KEY,
    host_id TEXT NOT NULL UNIQUE,
    hostname TEXT NOT NULL,
    os TEXT NOT NULL,
    api_key_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'offline',
    last_seen TIMESTAMPTZ,
    baseline_ready BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS metrics (
    id BIGSERIAL PRIMARY KEY,
    host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cpu DOUBLE PRECISION NOT NULL,
    mem DOUBLE PRECISION NOT NULL,
    disk DOUBLE PRECISION NOT NULL,
    net_in BIGINT NOT NULL,
    net_out BIGINT NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    resp_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS anomalies (
    id BIGSERIAL PRIMARY KEY,
    host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    log_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
    ml_flag BOOLEAN NOT NULL DEFAULT FALSE,
    rule_flag BOOLEAN NOT NULL DEFAULT FALSE,
    predicted BOOLEAN NOT NULL DEFAULT FALSE,
    top_feature TEXT,
    z_score DOUBLE PRECISION,
    explanation TEXT NOT NULL,
    raw_json JSONB NOT NULL DEFAULT '{}'::JSONB
);

CREATE TABLE IF NOT EXISTS alerts (
    id BIGSERIAL PRIMARY KEY,
    anomaly_id BIGINT NOT NULL REFERENCES anomalies(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'acknowledged', 'resolved')),
    ack_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    ack_at TIMESTAMPTZ,
    resolved_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    resolved_at TIMESTAMPTZ,
    repeat_count INTEGER NOT NULL DEFAULT 1 CHECK (repeat_count >= 1)
);

CREATE TABLE IF NOT EXISTS notifications_log (
    id BIGSERIAL PRIMARY KEY,
    alert_id BIGINT NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    success BOOLEAN NOT NULL,
    error TEXT
);

CREATE TABLE IF NOT EXISTS remediation_actions (
    id BIGSERIAL PRIMARY KEY,
    anomaly_id BIGINT NOT NULL REFERENCES anomalies(id) ON DELETE CASCADE,
    host_id TEXT NOT NULL REFERENCES hosts(host_id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS blocked_entities (
    id BIGSERIAL PRIMARY KEY,
    anomaly_id BIGINT NOT NULL REFERENCES anomalies(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('ip', 'user')),
    value TEXT NOT NULL,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    details JSONB NOT NULL DEFAULT '{}'::JSONB
);

CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_metrics_host_id ON metrics(host_id);
CREATE INDEX IF NOT EXISTS idx_metrics_ts ON metrics(ts);
CREATE INDEX IF NOT EXISTS idx_anomalies_host_id ON anomalies(host_id);
CREATE INDEX IF NOT EXISTS idx_anomalies_ts ON anomalies(ts);
CREATE INDEX IF NOT EXISTS idx_alerts_anomaly_id ON alerts(anomaly_id);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS idx_notifications_log_alert_id ON notifications_log(alert_id);
CREATE INDEX IF NOT EXISTS idx_notifications_log_sent_at ON notifications_log(sent_at);
CREATE INDEX IF NOT EXISTS idx_remediation_actions_host_id ON remediation_actions(host_id);
CREATE INDEX IF NOT EXISTS idx_remediation_actions_ts ON remediation_actions(ts);
CREATE INDEX IF NOT EXISTS idx_blocked_entities_ts ON blocked_entities(ts);
CREATE INDEX IF NOT EXISTS idx_audit_log_ts ON audit_log(ts);

INSERT INTO settings (name, value) VALUES
    ('cpu', '90'::JSONB),
    ('mem', '90'::JSONB),
    ('disk', '90'::JSONB),
    ('failed_logins', '10'::JSONB),
    ('resp_ms', '2000'::JSONB),
    ('error_count', '20'::JSONB)
ON CONFLICT (name) DO NOTHING;

CREATE OR REPLACE FUNCTION notify_new_alert() RETURNS TRIGGER AS $$
BEGIN
    PERFORM pg_notify('new_alert', NEW.id::TEXT);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS alerts_notify_new_alert ON alerts;
CREATE TRIGGER alerts_notify_new_alert
    AFTER INSERT ON alerts
    FOR EACH ROW
    EXECUTE FUNCTION notify_new_alert();
