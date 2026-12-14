from detector import rules, severity

T = dict(rules.DEFAULT_THRESHOLDS)


def test_metric_rules_hit_in_priority_order():
    hits = rules.check_metrics({"cpu": 97, "mem": 95, "disk": 50, "resp_ms": 100, "error_count": 0}, T)
    assert [h.feature for h in hits] == ["cpu", "mem"]
    assert "CPU 97% is above the limit of 90%" in hits[0].describe()


def test_metric_rules_ignore_missing_values():
    assert rules.check_metrics({"cpu": 10, "mem": 10, "disk": 10, "resp_ms": None}, T) == []


def test_failed_login_rule():
    assert rules.check_failed_logins(10, T) is None
    hit = rules.check_failed_logins(11, T)
    assert hit.feature == "failed_logins" and hit.value == 11


def test_severity_table():
    assert severity.classify(True, True) == "HIGH"
    assert severity.classify(True, False) == "MEDIUM"
    assert severity.classify(False, True) == "MEDIUM"
    assert severity.classify(False, False, predicted=True) == "LOW"
    assert severity.classify(False, False) is None


def test_higher():
    assert severity.higher("LOW", "HIGH") == "HIGH"
    assert severity.higher("MEDIUM", None) == "MEDIUM"
