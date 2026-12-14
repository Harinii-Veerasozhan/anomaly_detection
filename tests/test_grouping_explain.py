from datetime import datetime, timedelta, timezone

from detector.auth_window import AuthWindow
from detector.explain import explain_auth, remediation_for
from detector.grouping import decide
from detector.rules import RuleHit

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def alert(sev="MEDIUM", status="open", minutes_ago=1, predicted=False):
    return {"severity": sev, "status": status, "last_seen": NOW - timedelta(minutes=minutes_ago), "predicted": predicted}


def test_new_alert_when_none_open():
    assert decide(None, "HIGH", False, NOW, 10).action == "create"


def test_repeat_within_window_updates_and_upgrades():
    d = decide(alert("MEDIUM"), "HIGH", False, NOW, 10)
    assert d.action == "update" and d.severity == "HIGH" and d.upgraded


def test_repeat_never_downgrades():
    d = decide(alert("HIGH"), "MEDIUM", False, NOW, 10)
    assert d.severity == "HIGH" and not d.upgraded


def test_old_alert_starts_new_one():
    assert decide(alert(minutes_ago=30), "MEDIUM", False, NOW, 10).action == "create"


def test_prediction_becomes_real_alert():
    d = decide(alert("LOW", predicted=True), "HIGH", False, NOW, 10)
    assert d.severity == "HIGH" and d.predicted is False


def test_auth_window_counts_last_minute_only():
    w = AuthWindow()
    for i in range(12):
        w.add(100 + i, "root", "203.0.113.9", False)
    w.add(100, "alice", "10.0.0.2", True)
    f = w.features(111)
    assert f == {"failed_logins": 12, "distinct_ips": 1, "distinct_users": 1}
    assert w.top_failed_ip() == ("203.0.113.9", 12)
    assert w.features(200)["failed_logins"] == 0


def test_auth_explanation_and_remediation():
    text = explain_auth({"failed_logins": 12, "distinct_ips": 1, "distinct_users": 2},
                        RuleHit("failed_logins", 12, 10), None, "203.0.113.9", ["root", "admin"])
    assert "12 failed logins" in text and "203.0.113.9" in text and "root, admin" in text
    action, target = remediation_for("cpu", {"top_process": "python3"})
    assert "simulated" in action and target == "python3"
