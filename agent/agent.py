#!/usr/bin/env python3
"""
Monitoring agent: collects REAL data from the machine it runs on and streams it
to the anomaly detection server every few seconds.

What it collects (all real, nothing simulated):
  * CPU, memory, disk usage, network traffic, process count, busiest process  (psutil)
  * Response time of a URL you choose (default: the server's /api/health)
  * Error lines per minute from log files you choose (--watch-log) and, on Linux,
    from the system journal (journalctl -p err)
  * Login attempts:
      - Linux:   /var/log/auth.log or /var/log/secure, or journalctl (sshd, su, sudo, login)
      - Windows: Security event log, events 4625 (failed) and 4624 (successful interactive/remote)
    Reading these needs root / Administrator rights.

Usage:
  python agent.py --server http://localhost:3000 --api-key <KEY>
  python agent.py --server https://<codespace>-3000.app.github.dev --api-key <KEY>

Get the API key from the dashboard: Hosts -> Add host (admin only).
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import psutil
import requests

AGENT_VERSION = "1.1.0"
SYSTEM_INFO = {
    "cpu_count": psutil.cpu_count(logical=True),
    "mem_total_gb": round(psutil.virtual_memory().total / 1024**3, 1),
    "boot_time": psutil.boot_time(),
}
MAX_BATCH = 500
MAX_BUFFER_LINES = 20000

# ---------------------------------------------------------------------------
# Log line parsers (pure functions, unit tested)
# ---------------------------------------------------------------------------

_FAILED_SSH = re.compile(r"Failed (?:password|publickey|keyboard-interactive/pam) for (?:invalid user )?(?P<user>\S+) from (?P<ip>[0-9A-Fa-f.:]+)")
_ACCEPTED_SSH = re.compile(r"Accepted \S+ for (?P<user>\S+) from (?P<ip>[0-9A-Fa-f.:]+)")
_PAM_FAIL = re.compile(r"pam_unix\((?P<svc>[\w-]+):auth\): authentication failure;.*?(?:rhost=(?P<ip>\S*))?\s*(?:user=(?P<user>\S+))?\s*$")
_SU_FAIL = re.compile(r"FAILED (?:SU|su) .*?\(to (?P<target>\S+)\) (?P<user>\S+)")
_ERROR_LINE = re.compile(r"\b(ERROR|CRITICAL|FATAL|Traceback)\b")


def parse_linux_auth_line(line: str) -> dict | None:
    """Turn one auth.log / journal line into a login event, or None if it is not one."""
    m = _FAILED_SSH.search(line)
    if m:
        return {"username": m.group("user"), "source_ip": m.group("ip"), "success": False, "source": "ssh"}
    m = _ACCEPTED_SSH.search(line)
    if m:
        return {"username": m.group("user"), "source_ip": m.group("ip"), "success": True, "source": "ssh"}
    # PAM failures for su / sudo / login. sshd also logs a PAM line for every
    # failed password, which is already counted above, so skip sshd here.
    if "sshd" not in line:
        m = _PAM_FAIL.search(line)
        if m:
            return {
                "username": m.group("user") or "unknown",
                "source_ip": m.group("ip") or "local",
                "success": False,
                "source": m.group("svc"),
            }
        m = _SU_FAIL.search(line)
        if m:
            return {"username": m.group("target"), "source_ip": "local", "success": False, "source": "su"}
    return None


def is_error_line(line: str) -> bool:
    return bool(_ERROR_LINE.search(line))


_WIN_NS = {"e": "http://schemas.microsoft.com/win/2004/08/events/event"}
_INTERACTIVE_LOGON_TYPES = {"2", "7", "10", "11"}  # console, unlock, remote desktop, cached


def parse_windows_events(xml_text: str) -> tuple[list[dict], int]:
    """Parse `wevtutil qe Security /f:xml /e:Events` output.

    Returns (login events, highest EventRecordID seen).
    """
    events: list[dict] = []
    max_id = 0
    if not xml_text.strip():
        return events, max_id
    if "<Events>" not in xml_text:
        xml_text = f"<Events>{xml_text}</Events>"
    root = ET.fromstring(xml_text)
    for ev in root.findall("e:Event", _WIN_NS):
        system = ev.find("e:System", _WIN_NS)
        if system is None:
            continue
        event_id = (system.findtext("e:EventID", default="", namespaces=_WIN_NS) or "").strip()
        rec = system.findtext("e:EventRecordID", default="0", namespaces=_WIN_NS) or "0"
        max_id = max(max_id, int(rec))
        data = {d.get("Name"): (d.text or "") for d in ev.findall("e:EventData/e:Data", _WIN_NS)}
        user = data.get("TargetUserName", "") or "unknown"
        ip = data.get("IpAddress", "") or "local"
        if ip in ("-", "::1", "127.0.0.1"):
            ip = "local"
        if event_id == "4625":
            events.append({"username": user, "source_ip": ip, "success": False, "source": "windows"})
        elif event_id == "4624":
            if data.get("LogonType") in _INTERACTIVE_LOGON_TYPES and not user.endswith("$"):
                events.append({"username": user, "source_ip": ip, "success": True, "source": "windows"})
    return events, max_id


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class FileTailer:
    """Follows a log file like `tail -F`, surviving log rotation."""

    def __init__(self, path: str, from_start: bool = False):
        self.path = path
        self.pos = 0
        self.inode = None
        self._open(from_start)

    def _open(self, from_start: bool) -> None:
        try:
            st = os.stat(self.path)
        except OSError:
            self.inode = None
            self.pos = 0
            return
        self.inode = (st.st_dev, st.st_ino)
        self.pos = 0 if from_start else st.st_size

    def read_new_lines(self) -> list[str]:
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        if self.inode != (st.st_dev, st.st_ino) or st.st_size < self.pos:
            # rotated or truncated: start reading the new file from the beginning
            self.inode = (st.st_dev, st.st_ino)
            self.pos = 0
        if st.st_size == self.pos:
            return []
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(self.pos)
                data = fh.read(5_000_000)
                self.pos = fh.tell()
        except OSError:
            return []
        return data.splitlines()


class LinuxAuthSource:
    """Real login attempts on Linux, from the auth log file or the systemd journal."""

    FILES = ["/var/log/auth.log", "/var/log/secure"]

    def __init__(self):
        self.tailer = None
        self.cursor = None
        self.mode = None
        for path in self.FILES:
            if os.path.exists(path):
                if os.access(path, os.R_OK):
                    self.tailer = FileTailer(path)
                    self.mode = f"file {path}"
                else:
                    print(f"[agent] {path} exists but is not readable. Run the agent with sudo to monitor logins.")
                break
        if self.mode is None and shutil.which("journalctl"):
            out = self._journal(["-n", "1"])
            if out is not None:
                self.mode = "journalctl"
                for line in out.splitlines():
                    try:
                        self.cursor = json.loads(line).get("__CURSOR")
                    except json.JSONDecodeError:
                        pass
        print(f"[agent] login source: {self.mode or 'none found on this machine'}")

    @staticmethod
    def _journal(extra: list[str]) -> str | None:
        cmd = ["journalctl", "--no-pager", "-o", "json",
               "-t", "sshd", "-t", "sshd-session", "-t", "su", "-t", "sudo", "-t", "login"] + extra
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return res.stdout if res.returncode == 0 else None

    def poll(self) -> list[dict]:
        lines: list[str] = []
        if self.tailer:
            lines = self.tailer.read_new_lines()
        elif self.mode == "journalctl":
            extra = ["--after-cursor", self.cursor] if self.cursor else ["--since", "-10s"]
            out = self._journal(extra) or ""
            for raw in out.splitlines():
                try:
                    entry = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                self.cursor = entry.get("__CURSOR", self.cursor)
                msg = entry.get("MESSAGE")
                if isinstance(msg, str):
                    lines.append(f"{entry.get('SYSLOG_IDENTIFIER', '')}: {msg}")
        events = []
        for line in lines:
            ev = parse_linux_auth_line(line)
            if ev:
                events.append(ev)
        return events


class WindowsAuthSource:
    """Real login attempts on Windows from the Security event log (needs Administrator)."""

    def __init__(self):
        self.last_id = 0
        self.enabled = False
        out = self._query("*[System[(EventID=4624 or EventID=4625)]]", count=1, newest_first=True)
        if out is None:
            print("[agent] Cannot read the Windows Security log. Run the agent as Administrator to monitor logins.")
            return
        try:
            _, self.last_id = parse_windows_events(out)
            self.enabled = True
            print("[agent] login source: Windows Security event log")
        except ET.ParseError:
            print("[agent] Could not parse the Windows Security log output.")

    @staticmethod
    def _query(xpath: str, count: int = 200, newest_first: bool = False) -> str | None:
        cmd = ["wevtutil", "qe", "Security", f"/q:{xpath}", "/f:xml", "/e:Events", f"/c:{count}"]
        if newest_first:
            cmd.append("/rd:true")
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return res.stdout if res.returncode == 0 else None

    def poll(self) -> list[dict]:
        if not self.enabled:
            return []
        xpath = f"*[System[(EventID=4624 or EventID=4625) and EventRecordID > {self.last_id}]]"
        out = self._query(xpath)
        if not out:
            return []
        try:
            events, max_id = parse_windows_events(out)
        except ET.ParseError:
            return []
        self.last_id = max(self.last_id, max_id)
        return events


class ErrorCounter:
    """Counts real error lines in the last 60 seconds."""

    def __init__(self, watch_logs: list[str], use_journal: bool):
        self.tailers = [FileTailer(p) for p in watch_logs]
        for p in watch_logs:
            if not os.path.exists(p):
                print(f"[agent] watched log {p} does not exist yet; it will be read when it appears.")
        self.use_journal = use_journal and platform.system() == "Linux" and shutil.which("journalctl") is not None
        self.events: collections.deque[float] = collections.deque()
        self.windows = platform.system() == "Windows"

    def _journal_errors(self) -> int:
        try:
            res = subprocess.run(["journalctl", "-p", "err", "--since", "-60s", "-q", "--no-pager", "-o", "cat"],
                                 capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return 0
        return len([ln for ln in res.stdout.splitlines() if ln.strip()]) if res.returncode == 0 else 0

    def _windows_errors(self) -> int:
        xpath = "*[System[(Level=1 or Level=2) and TimeCreated[timediff(@SystemTime) <= 60000]]]"
        total = 0
        for log in ("System", "Application"):
            try:
                res = subprocess.run(["wevtutil", "qe", log, f"/q:{xpath}", "/f:xml", "/e:Events", "/c:500"],
                                     capture_output=True, text=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if res.returncode == 0:
                total += res.stdout.count("<Event ")
        return total

    def count_last_minute(self) -> int:
        now = time.time()
        for t in self.tailers:
            for line in t.read_new_lines():
                if is_error_line(line):
                    self.events.append(now)
        while self.events and self.events[0] < now - 60:
            self.events.popleft()
        total = len(self.events)
        if self.use_journal:
            total += self._journal_errors()
        if self.windows:
            total += self._windows_errors()
        return total


class MetricCollector:
    def __init__(self, check_url: str | None):
        self.check_url = check_url
        self.disk_path = "C:\\" if platform.system() == "Windows" else "/"
        psutil.cpu_percent(None)  # first call primes the counter
        self.last_net = psutil.net_io_counters()
        self.last_time = time.time()
        self.procs: dict[int, psutil.Process] = {}

    def _top_processes(self, n: int = 5) -> list[dict]:
        """The busiest processes right now (CPU % since the last reading, memory %)."""
        procs = []
        seen = set()
        for p in psutil.process_iter(["name"]):
            seen.add(p.pid)
            proc = self.procs.get(p.pid)
            if proc is None:
                self.procs[p.pid] = p
                try:
                    p.cpu_percent(None)  # first call only primes the counter
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
                continue
            try:
                cpu = proc.cpu_percent(None)
                mem = proc.memory_percent()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            name = (p.info.get("name") or "?")[:120]
            if name in ("System Idle Process", "idle"):
                continue
            procs.append({"name": name, "cpu": round(cpu, 1), "mem": round(min(mem, 100.0), 1)})
        for pid in list(self.procs):
            if pid not in seen:
                del self.procs[pid]
        procs.sort(key=lambda x: (x["cpu"], x["mem"]), reverse=True)
        return procs[:n]

    def _response_ms(self) -> float | None:
        if not self.check_url:
            return None
        start = time.perf_counter()
        try:
            requests.get(self.check_url, timeout=5)
        except requests.RequestException:
            return 5000.0  # unreachable or timed out: report as a 5 s response
        return round((time.perf_counter() - start) * 1000, 1)

    def collect(self) -> dict:
        now = time.time()
        net = psutil.net_io_counters()
        elapsed = max(now - self.last_time, 0.001)
        net_in = (net.bytes_recv - self.last_net.bytes_recv) / 1024 / elapsed
        net_out = (net.bytes_sent - self.last_net.bytes_sent) / 1024 / elapsed
        self.last_net, self.last_time = net, now
        top = self._top_processes()
        return {
            "kind": "metrics",
            "cpu": round(psutil.cpu_percent(None), 1),
            "mem": round(psutil.virtual_memory().percent, 1),
            "disk": round(psutil.disk_usage(self.disk_path).percent, 1),
            "net_in": round(max(net_in, 0.0), 1),
            "net_out": round(max(net_out, 0.0), 1),
            "process_count": len(psutil.pids()),
            "resp_ms": self._response_ms(),
            "top_process": top[0]["name"] if top else None,
            "top_processes": top,
        }


# ---------------------------------------------------------------------------
# Sending, with an on-disk buffer when the server is unreachable
# ---------------------------------------------------------------------------


class Sender:
    def __init__(self, server: str, api_key: str, buffer_file: Path):
        self.url = server.rstrip("/") + "/api/ingest"
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": api_key, "Content-Type": "application/json"})
        self.buffer_file = buffer_file
        self.lock = threading.Lock()
        self.warned = False

    def _post(self, records: list[dict]) -> bool:
        body = {
            "agent_version": AGENT_VERSION,
            "hostname": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()}",
            "system": SYSTEM_INFO,
            "records": records,
        }
        try:
            r = self.session.post(self.url, json=body, timeout=10, allow_redirects=False)
        except requests.RequestException as exc:
            self._warn(f"server unreachable ({exc.__class__.__name__}); buffering data")
            return False
        if r.status_code == 200:
            self.warned = False
            return True
        if r.status_code in (301, 302, 303, 307, 308) or "text/html" in r.headers.get("content-type", ""):
            self._warn("got a login page instead of the API. In Codespaces, set port 3000 to Public "
                       "(Ports tab, right-click, Port Visibility, Public).")
            return False
        if r.status_code == 401:
            print("[agent] API key rejected (401). Check --api-key against the key shown when the host was added.")
            sys.exit(1)
        self._warn(f"server returned {r.status_code}: {r.text[:200]}")
        return False

    def _warn(self, msg: str) -> None:
        if not self.warned:
            print(f"[agent] {msg}")
            self.warned = True

    def _buffer(self, records: list[dict]) -> None:
        with self.lock:
            lines = []
            if self.buffer_file.exists():
                lines = self.buffer_file.read_text(encoding="utf-8").splitlines()
            lines.extend(json.dumps(r) for r in records)
            lines = lines[-MAX_BUFFER_LINES:]
            self.buffer_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _flush_buffer(self) -> None:
        with self.lock:
            if not self.buffer_file.exists():
                return
            lines = [ln for ln in self.buffer_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        sent = 0
        while sent < len(lines):
            batch = [json.loads(ln) for ln in lines[sent:sent + MAX_BATCH]]
            if not self._post(batch):
                break
            sent += len(batch)
        with self.lock:
            remaining = lines[sent:]
            if remaining:
                self.buffer_file.write_text("\n".join(remaining) + "\n", encoding="utf-8")
            else:
                self.buffer_file.unlink(missing_ok=True)
        if sent:
            print(f"[agent] re-sent {sent} buffered records")

    def send(self, records: list[dict]) -> None:
        if not records:
            return
        if self._post(records):
            self._flush_buffer()
        else:
            self._buffer(records)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> None:
    ap = argparse.ArgumentParser(description="Real-time monitoring agent")
    ap.add_argument("--server", required=True, help="Dashboard address, e.g. http://localhost:3000")
    ap.add_argument("--api-key", default=os.environ.get("AGENT_API_KEY"), help="Host API key (or env AGENT_API_KEY)")
    ap.add_argument("--interval", type=float, default=2.0, help="Seconds between metric readings (default 2)")
    ap.add_argument("--check-url", default=None, help="URL whose response time is measured (default: server /api/health)")
    ap.add_argument("--no-check-url", action="store_true", help="Do not measure response time")
    ap.add_argument("--watch-log", action="append", default=[], help="Log file to count ERROR lines in (repeatable)")
    ap.add_argument("--no-auth", action="store_true", help="Do not read login logs")
    ap.add_argument("--no-journal-errors", action="store_true", help="Do not count journalctl error lines (Linux)")
    ap.add_argument("--buffer-file", default=str(Path(__file__).with_name("agent_buffer.jsonl")))
    args = ap.parse_args()

    if not args.api_key:
        ap.error("--api-key is required (or set AGENT_API_KEY)")

    check_url = None if args.no_check_url else (args.check_url or args.server.rstrip("/") + "/api/health")
    collector = MetricCollector(check_url)
    errors = ErrorCounter(args.watch_log, use_journal=not args.no_journal_errors)
    auth = None
    if not args.no_auth:
        system = platform.system()
        if system == "Linux":
            auth = LinuxAuthSource()
        elif system == "Windows":
            auth = WindowsAuthSource()
        else:
            print(f"[agent] login monitoring is not supported on {system}; metrics only.")
    sender = Sender(args.server, args.api_key, Path(args.buffer_file))

    print(f"[agent] {socket.gethostname()} ({platform.system()}) -> {sender.url} every {args.interval}s")
    if check_url:
        print(f"[agent] measuring response time of {check_url}")
    for p in args.watch_log:
        print(f"[agent] counting error lines in {p}")

    time.sleep(1)  # let the first CPU / network readings settle
    try:
        while True:
            started = time.time()
            records = []
            metric = collector.collect()
            metric["error_count"] = errors.count_last_minute()
            metric["ts"] = now_iso()
            records.append(metric)
            if auth:
                for ev in auth.poll():
                    ev.update({"kind": "auth", "ts": now_iso()})
                    records.append(ev)
            sender.send(records)
            logins = sum(1 for r in records if r["kind"] == "auth")
            print(f"[agent] {datetime.now():%H:%M:%S} cpu={metric['cpu']}% mem={metric['mem']}% "
                  f"disk={metric['disk']}% resp={metric['resp_ms']}ms errors/min={metric['error_count']} "
                  f"logins={logins}", flush=True)
            time.sleep(max(0.0, args.interval - (time.time() - started)))
    except KeyboardInterrupt:
        print("\n[agent] stopped")


if __name__ == "__main__":
    main()
