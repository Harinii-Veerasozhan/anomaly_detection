import socket

import agent as agent_module
from agent import (
    collect_inventory,
    detect_level,
    FileTailer,
    LogCollector,
    is_error_line,
    parse_linux_auth_line,
    parse_lsusb,
    parse_lspci,
    parse_windows_events,
)


def test_ssh_failed_password():
    ev = parse_linux_auth_line("Dec 13 10:00:01 host sshd[123]: Failed password for root from 203.0.113.5 port 5022 ssh2")
    assert ev == {"username": "root", "source_ip": "203.0.113.5", "success": False, "source": "ssh"}


def test_ssh_invalid_user():
    ev = parse_linux_auth_line("sshd[9]: Failed password for invalid user oracle from 198.51.100.7 port 1 ssh2")
    assert ev["username"] == "oracle" and not ev["success"]


def test_ssh_accepted():
    ev = parse_linux_auth_line("sshd[9]: Accepted publickey for alice from 10.0.0.4 port 22 ssh2: ED25519")
    assert ev["success"] and ev["username"] == "alice" and ev["source_ip"] == "10.0.0.4"


def test_sudo_pam_failure():
    line = ("sudo: pam_unix(sudo:auth): authentication failure; logname=bob uid=1000 euid=0 "
            "tty=/dev/pts/0 ruser=bob rhost=  user=bob")
    ev = parse_linux_auth_line(line)
    assert ev["username"] == "bob" and ev["source"] == "sudo" and not ev["success"]


def test_sshd_pam_line_not_double_counted():
    line = "sshd[1]: pam_unix(sshd:auth): authentication failure; logname= uid=0 euid=0 tty=ssh ruser= rhost=1.2.3.4 user=root"
    assert parse_linux_auth_line(line) is None


def test_unrelated_line():
    assert parse_linux_auth_line("CRON[1]: (root) CMD (run-parts)") is None


WIN = """<Events>
<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><EventID>4625</EventID>
<EventRecordID>501</EventRecordID></System><EventData><Data Name='TargetUserName'>admin</Data>
<Data Name='LogonType'>3</Data><Data Name='IpAddress'>192.168.1.50</Data></EventData></Event>
<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><EventID>4624</EventID>
<EventRecordID>502</EventRecordID></System><EventData><Data Name='TargetUserName'>harini</Data>
<Data Name='LogonType'>2</Data><Data Name='IpAddress'>127.0.0.1</Data></EventData></Event>
<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><EventID>4624</EventID>
<EventRecordID>503</EventRecordID></System><EventData><Data Name='TargetUserName'>SYSTEM</Data>
<Data Name='LogonType'>5</Data><Data Name='IpAddress'>-</Data></EventData></Event>
</Events>"""


def test_windows_events():
    events, max_id = parse_windows_events(WIN)
    assert max_id == 503
    assert events == [
        {"username": "admin", "source_ip": "192.168.1.50", "success": False, "source": "windows"},
        {"username": "harini", "source_ip": "local", "success": True, "source": "windows"},
    ]


def test_error_lines():
    assert is_error_line("2026-12-13 10:00:00 ERROR backend: boom")
    assert is_error_line("Traceback (most recent call last):")
    assert not is_error_line("2026-12-13 10:00:00 INFO backend: GET /api/health -> 200")


def test_parse_lsusb():
    devices = parse_lsusb(
        "Bus 001 Device 004: ID 046d:c534 Logitech, Inc. Unifying Receiver\n"
        "Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub\n"
        "not an lsusb line"
    )
    assert devices == [
        {"bus": "001", "device": "004", "id": "046d:c534", "description": "Logitech, Inc. Unifying Receiver"},
        {"bus": "002", "device": "001", "id": "1d6b:0003", "description": "Linux Foundation 3.0 root hub"},
    ]


def test_parse_lspci():
    output = (
        "00:02.0 VGA compatible controller: Intel Corporation UHD Graphics\n"
        "01:00.0 3D controller: NVIDIA Corporation Device 2684\n"
        "02:00.0 Ethernet controller: Intel Corporation"
    )
    assert parse_lspci(output) == [
        "00:02.0 VGA compatible controller: Intel Corporation UHD Graphics",
        "01:00.0 3D controller: NVIDIA Corporation Device 2684",
    ]


def test_detect_level_precedence():
    assert detect_level("fatal error: service stopped") == "CRITICAL"
    assert detect_level("Traceback (most recent call last)") == "ERROR"
    assert detect_level("WARNING: retrying") == "WARNING"
    assert detect_level("debug: detail") == "DEBUG"
    assert detect_level("service ready") == "INFO"


def test_file_tailer_line_limit_keeps_backlog(tmp_path):
    log_path = tmp_path / "machine.log"
    log_path.write_text("first\nsecond\nthird\n")
    tailer = FileTailer(str(log_path), from_start=True)
    assert tailer.read_new_lines(max_lines=2) == ["first", "second"]
    assert tailer.read_new_lines() == ["third"]


def test_log_collector_caps_each_batch_at_200_and_keeps_backlog(tmp_path, monkeypatch):
    log_path = tmp_path / "machine.log"
    log_path.write_text("")
    monkeypatch.setattr(agent_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(agent_module.shutil, "which", lambda _: None)
    collector = LogCollector([str(log_path)])
    log_path.write_text("".join(f"line {number}\n" for number in range(205)))
    first_batch = collector.poll()
    second_batch = collector.poll()
    assert len(first_batch) == 200
    assert len(second_batch) == 5


def test_collect_inventory_has_hostname_and_ram(monkeypatch):
    monkeypatch.setattr(agent_module.shutil, "which", lambda _: None)
    inventory = collect_inventory()
    assert inventory["hostname"] == socket.gethostname()
    assert inventory["ram_total_gb"] > 0
