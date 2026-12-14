from agent import is_error_line, parse_linux_auth_line, parse_windows_events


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
