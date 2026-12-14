import numpy as np

from detector.models import METRIC_FEATURES, HostModel, vectorize


def normal_record(rng):
    return {"cpu": rng.normal(25, 5), "mem": rng.normal(50, 1), "disk": 60.0, "net_in": rng.normal(100, 10),
            "net_out": rng.normal(50, 5), "resp_ms": rng.normal(40, 5), "error_count": 0}


def trained(tmp_path):
    rng = np.random.default_rng(1)
    m = HostModel("test-host", "metrics", METRIC_FEATURES, baseline_size=120, model_dir=str(tmp_path))
    done = False
    for _ in range(120):
        done = m.add_baseline(vectorize(normal_record(rng), METRIC_FEATURES)) or done
    assert done and m.ready
    return m, rng


def test_normal_readings_are_not_flagged(tmp_path):
    m, rng = trained(tmp_path)
    flags = [m.score(vectorize(normal_record(rng), METRIC_FEATURES)).ml_flag for _ in range(200)]
    assert sum(flags) <= 2


def test_cpu_spike_is_flagged_and_explained(tmp_path):
    m, rng = trained(tmp_path)
    r = normal_record(rng)
    r["cpu"] = 98
    s = m.score(vectorize(r, METRIC_FEATURES))
    assert s.ml_flag
    assert s.top_feature == "cpu" and s.top_z > 10


def test_constant_feature_uses_std_floor(tmp_path):
    m, rng = trained(tmp_path)
    r = normal_record(rng)
    r["disk"] = 60.3  # disk never changed in training; a 0.3 % change must not look extreme
    s = m.score(vectorize(r, METRIC_FEATURES))
    assert abs(s.z_scores["disk"]) < 1


def test_model_save_and_load(tmp_path):
    m, rng = trained(tmp_path)
    m.save()
    m2 = HostModel("test-host", "metrics", METRIC_FEATURES, 120, str(tmp_path))
    assert m2.load() and m2.ready
    x = vectorize(normal_record(rng), METRIC_FEATURES)
    assert m.score(x).ml_score == m2.score(x).ml_score
    m2.reset()
    assert not m2.ready and not m2.load()
