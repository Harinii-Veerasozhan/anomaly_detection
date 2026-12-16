from datetime import datetime, timedelta, timezone

import pytest

from backend.api import db
from backend.api.storage_helpers import should_deduplicate_log
from detector.rollup import minute_bucket, rollup_metrics


def test_stream_closes_named_cursor_before_committing(monkeypatch):
    events = []

    class Cursor:
        closed = False
        itersize = 0

        def execute(self, sql, params):
            events.append("execute")

        def fetchmany(self, size):
            if not getattr(self, "fetched", False):
                self.fetched = True
                return [{"value": 1}]
            return []

        def close(self):
            events.append("cursor.close")
            self.closed = True

    class Connection:
        def cursor(self, **kwargs):
            return Cursor()

        def commit(self):
            events.append("commit")

        def rollback(self):
            events.append("rollback")

    class Pool:
        def getconn(self):
            return Connection()

        def putconn(self, conn):
            events.append("putconn")

    monkeypatch.setattr(db, "_pool", Pool())

    assert list(db.stream("SELECT 1")) == [{"value": 1}]
    assert events == ["execute", "cursor.close", "commit", "putconn"]


def test_stream_rolls_back_after_early_close_and_closes_cursor_first(monkeypatch):
    events = []

    class Cursor:
        closed = False
        itersize = 0

        def execute(self, sql, params):
            pass

        def fetchmany(self, size):
            return [{"value": 1}, {"value": 2}]

        def close(self):
            events.append("cursor.close")
            self.closed = True

    class Connection:
        def cursor(self, **kwargs):
            return Cursor()

        def commit(self):
            events.append("commit")

        def rollback(self):
            events.append("rollback")

    class Pool:
        def getconn(self):
            return Connection()

        def putconn(self, conn):
            events.append("putconn")

    monkeypatch.setattr(db, "_pool", Pool())
    stream = db.stream("SELECT 1")
    assert next(stream) == {"value": 1}
    stream.close()
    assert events == ["cursor.close", "rollback", "putconn"]


def test_log_deduplication_only_combines_matching_info_or_debug_within_60_seconds():
    first = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)
    assert should_deduplicate_log(
        "INFO", first, first + timedelta(seconds=60),
        same_source=True, same_message=True,
    )
    assert not should_deduplicate_log(
        "INFO", first, first + timedelta(seconds=60, microseconds=1),
        same_source=True, same_message=True,
    )
    assert not should_deduplicate_log(
        "WARNING", first, first, same_source=True, same_message=True,
    )
    assert not should_deduplicate_log(
        "DEBUG", first, first.replace(minute=1, second=1),
        same_source=True, same_message=True,
    )
    assert not should_deduplicate_log(
        "INFO", first, first, same_source=False, same_message=True,
    )
    assert not should_deduplicate_log(
        "INFO", first, first, same_source=True, same_message=False,
    )


def test_log_deduplication_rejects_out_of_order_timestamps():
    previous = datetime(2026, 12, 16, 5, 0, 1, tzinfo=timezone.utc)
    incoming = datetime(2026, 12, 16, 5, 0, tzinfo=timezone.utc)
    assert not should_deduplicate_log(
        "INFO", previous, incoming, same_source=True, same_message=True,
    )


def test_metric_minute_rollup_calculates_averages_and_peaks():
    rows = [
        {"cpu": 20, "mem": 40, "disk": 60, "net_in": 10, "net_out": 4,
         "resp_ms": 5, "error_count": 1},
        {"cpu": 80, "mem": 50, "disk": 70, "net_in": 30, "net_out": 8,
         "resp_ms": 15, "error_count": 3},
    ]
    result = rollup_metrics(rows)
    assert result == {
        "sample_count": 2,
        "cpu_count": 2,
        "mem_count": 2,
        "disk_count": 2,
        "net_in_count": 2,
        "net_out_count": 2,
        "resp_ms_count": 2,
        "cpu_avg": 50,
        "cpu_max": 80,
        "mem_avg": 45,
        "mem_max": 50,
        "disk_avg": 65,
        "disk_max": 70,
        "net_in_avg": 20,
        "net_in_max": 30,
        "net_out_avg": 6,
        "net_out_max": 8,
        "resp_ms_avg": 10,
        "resp_ms_max": 15,
        "error_count_max": 3,
    }


def test_metric_minute_rollup_averages_only_present_values():
    result = rollup_metrics([
        {"cpu": 10, "mem": None, "disk": 30, "net_in": None, "net_out": 4,
         "resp_ms": None, "error_count": None},
        {"cpu": None, "mem": 50, "disk": None, "net_in": 20, "net_out": None,
         "resp_ms": 8, "error_count": 2},
    ])
    assert result["sample_count"] == 2
    assert result["cpu_count"] == result["mem_count"] == 1
    assert result["disk_count"] == result["net_in_count"] == 1
    assert result["net_out_count"] == result["resp_ms_count"] == 1
    assert result["cpu_avg"] == 10
    assert result["mem_avg"] == 50
    assert result["net_in_avg"] == 20
    assert result["resp_ms_avg"] == 8


def test_minute_bucket_normalizes_timezone_and_requires_data():
    assert minute_bucket("2026-12-16T05:03:42+00:00") == datetime(2026, 12, 16, 5, 3, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        rollup_metrics([])
