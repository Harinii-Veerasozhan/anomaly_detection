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

`bash run.sh` registers the detected machine, generates its API key, and starts this agent.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

import psutil
import requests

_PSUTIL_UNAVAILABLE = (OSError, psutil.Error, NotImplementedError)

AGENT_VERSION = "1.1.0"
SYSTEM_INFO = {
    "cpu_count": psutil.cpu_count(logical=True),
    "mem_total_gb": round(psutil.virtual_memory().total / 1024**3, 1),
    "boot_time": psutil.boot_time(),
}
MAX_BATCH = 500
MAX_BUFFER_LINES = 20000
MAX_LOG_LINES_PER_INTERVAL = 200

# ---------------------------------------------------------------------------
# Log line parsers (pure functions, unit tested)
# ---------------------------------------------------------------------------

_FAILED_SSH = re.compile(r"Failed (?:password|publickey|keyboard-interactive/pam) for (?:invalid user )?(?P<user>\S+) from (?P<ip>[0-9A-Fa-f.:]+)")
_ACCEPTED_SSH = re.compile(r"Accepted \S+ for (?P<user>\S+) from (?P<ip>[0-9A-Fa-f.:]+)")
_PAM_FAIL = re.compile(r"pam_unix\((?P<svc>[\w-]+):auth\): authentication failure;.*?(?:rhost=(?P<ip>\S*))?\s*(?:user=(?P<user>\S+))?\s*$")
_SU_FAIL = re.compile(r"FAILED (?:SU|su) .*?\(to (?P<target>\S+)\) (?P<user>\S+)")
_ERROR_LINE = re.compile(r"\b(ERROR|CRITICAL|FATAL|Traceback)\b")
_LOG_LEVEL_PATTERNS = (
    (re.compile(r"\b(?:CRITICAL|FATAL)\b", re.IGNORECASE), "CRITICAL"),
    (re.compile(r"\b(?:ERROR|Traceback)\b", re.IGNORECASE), "ERROR"),
    (re.compile(r"\bWARN(?:ING)?\b", re.IGNORECASE), "WARNING"),
    (re.compile(r"\bDEBUG\b", re.IGNORECASE), "DEBUG"),
)
_LSPCI_GPU = re.compile(r"\b(?:VGA compatible controller|3D controller|Display controller):", re.IGNORECASE)


def detect_level(line: str) -> str:
    """Classify a real log line without changing its original message."""
    for pattern, level in _LOG_LEVEL_PATTERNS:
        if pattern.search(line):
            return level
    return "INFO"


def parse_lsusb(output: str) -> list[dict]:
    """Parse `lsusb` output into stable device descriptions."""
    devices = []
    pattern = re.compile(
        r"^Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})(?:\s+(.*))?$"
    )
    for line in output.splitlines():
        match = pattern.match(line.strip())
        if match:
            devices.append({
                "bus": match.group(1),
                "device": match.group(2),
                "id": match.group(3),
                "description": (match.group(4) or "").strip(),
            })
    return devices


def parse_lspci(output: str) -> list[str]:
    """Return display, VGA, and 3D controller lines from `lspci` output."""
    return [line.strip() for line in output.splitlines() if _LSPCI_GPU.search(line)]


def _command_output(command: list[str]) -> str | None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _cpu_model() -> str | None:
    if platform.system() == "Linux":
        try:
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as cpuinfo:
                for line in cpuinfo:
                    key, separator, value = line.partition(":")
                    if separator and key.strip().lower() == "model name" and value.strip():
                        return value.strip()
        except OSError:
            pass
    try:
        return platform.processor() or None
    except (OSError, RuntimeError):
        return None


def collect_inventory() -> dict:
    """Collect optional details about the real machine running this agent."""
    inventory = {
        "hostname": None,
        "os": None,
        "kernel": None,
        "architecture": None,
        "cpu_model": None,
        "cores_physical": None,
        "cores_logical": None,
        "cpu_max_mhz": None,
        "ram_total_gb": None,
        "swap_total_gb": None,
        "disks": [],
        "network": [],
        "battery": None,
        "temperatures": {},
        "usb_devices": [],
        "gpus": [],
        "logged_in_users": [],
        "listening_services": [],
        "docker_containers": [],
        "boot_time": None,
    }

    try:
        inventory["hostname"] = socket.gethostname() or None
    except OSError:
        pass
    try:
        if platform.system() == "Linux" and hasattr(platform, "freedesktop_os_release"):
            inventory["os"] = platform.freedesktop_os_release().get("PRETTY_NAME") or None
        else:
            inventory["os"] = platform.platform() or None
    except (OSError, AttributeError):
        inventory["os"] = platform.system() or None
    try:
        inventory["kernel"] = platform.release() or None
        inventory["architecture"] = platform.machine() or None
    except OSError:
        pass
    inventory["cpu_model"] = _cpu_model()

    for name, logical in (("cores_physical", False), ("cores_logical", True)):
        try:
            inventory[name] = psutil.cpu_count(logical=logical)
        except _PSUTIL_UNAVAILABLE:
            pass
    try:
        frequency = psutil.cpu_freq()
        if frequency and frequency.max and math.isfinite(frequency.max):
            inventory["cpu_max_mhz"] = round(frequency.max, 1)
    except _PSUTIL_UNAVAILABLE + (AttributeError,):
        pass
    try:
        inventory["ram_total_gb"] = round(psutil.virtual_memory().total / 1024**3, 2)
    except _PSUTIL_UNAVAILABLE:
        pass
    try:
        inventory["swap_total_gb"] = round(psutil.swap_memory().total / 1024**3, 2)
    except _PSUTIL_UNAVAILABLE:
        pass
    try:
        partitions = psutil.disk_partitions(all=False)
    except _PSUTIL_UNAVAILABLE:
        partitions = []
    for partition in partitions:
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except _PSUTIL_UNAVAILABLE:
            continue
        inventory["disks"].append({
            "device": partition.device,
            "mountpoint": partition.mountpoint,
            "fstype": partition.fstype,
            "total_gb": round(usage.total / 1024**3, 2),
            "used_percent": round(usage.percent, 1),
        })

    try:
        interfaces = psutil.net_if_addrs()
        interface_stats = psutil.net_if_stats()
    except _PSUTIL_UNAVAILABLE:
        interfaces, interface_stats = {}, {}
    if not isinstance(interfaces, dict):
        interfaces = {}
    if not isinstance(interface_stats, dict):
        interface_stats = {}
    for name, stats in interface_stats.items():
        if name == "lo":
            continue
        addresses = interfaces.get(name, [])
        ipv4 = next((address.address for address in addresses if address.family == socket.AF_INET), None)
        mac_families = {getattr(psutil, "AF_LINK", object()), getattr(socket, "AF_PACKET", object())}
        mac = next((address.address for address in addresses if address.family in mac_families), None)
        inventory["network"].append({
            "name": name,
            "is_up": bool(stats.isup),
            "speed_mbps": stats.speed or None,
            "ipv4": ipv4,
            "mac": mac,
        })

    try:
        battery = psutil.sensors_battery()
        if battery is not None:
            inventory["battery"] = {
                "percent": round(battery.percent, 1)
                if battery.percent is not None and math.isfinite(battery.percent) else None,
                "plugged": battery.power_plugged,
            }
    except _PSUTIL_UNAVAILABLE + (AttributeError,):
        pass
    try:
        temperatures = psutil.sensors_temperatures()
    except _PSUTIL_UNAVAILABLE + (AttributeError,):
        temperatures = {}
    if not isinstance(temperatures, dict):
        temperatures = {}
    for sensor, readings in temperatures.items():
        current = [reading.current for reading in readings
                   if reading.current is not None and math.isfinite(reading.current)]
        if current:
            inventory["temperatures"][sensor] = round(max(current), 1)

    if platform.system() == "Linux":
        if shutil.which("lsusb"):
            usb_output = _command_output(["lsusb"])
            if usb_output is not None:
                inventory["usb_devices"] = parse_lsusb(usb_output)
        if not inventory["usb_devices"]:
            try:
                for product in Path("/sys/bus/usb/devices").glob("*/product"):
                    try:
                        value = product.read_text(encoding="utf-8", errors="replace").strip()
                    except OSError:
                        continue
                    if value:
                        inventory["usb_devices"].append(value)
            except OSError:
                pass

    if shutil.which("lspci"):
        lspci_output = _command_output(["lspci"])
        if lspci_output is not None:
            inventory["gpus"].extend(parse_lspci(lspci_output))
    if shutil.which("nvidia-smi"):
        nvidia_output = _command_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
        if nvidia_output is not None:
            inventory["gpus"].extend(line.strip() for line in nvidia_output.splitlines() if line.strip())
    inventory["gpus"] = list(dict.fromkeys(inventory["gpus"]))

    try:
        for user in psutil.users():
            inventory["logged_in_users"].append({
                "name": user.name,
                "terminal": user.terminal,
                "host": user.host,
                "started": user.started,
            })
    except _PSUTIL_UNAVAILABLE:
        pass
    try:
        connections = psutil.net_connections(kind="inet")
    except _PSUTIL_UNAVAILABLE:
        connections = []
    for connection in connections:
        if connection.status != psutil.CONN_LISTEN or len(inventory["listening_services"]) >= 30:
            continue
        try:
            port = connection.laddr.port
        except AttributeError:
            continue
        process_name = None
        if connection.pid:
            try:
                process_name = psutil.Process(connection.pid).name()
            except _PSUTIL_UNAVAILABLE:
                pass
        inventory["listening_services"].append({"port": port, "process": process_name})

    if shutil.which("docker"):
        docker_output = _command_output(["docker", "ps", "--format", "{{.Names}}"])
        if docker_output is not None:
            inventory["docker_containers"] = [
                line.strip() for line in docker_output.splitlines() if line.strip()
            ][:30]
    try:
        inventory["boot_time"] = psutil.boot_time()
    except _PSUTIL_UNAVAILABLE:
        pass
    return inventory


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

    def read_new_lines(self, max_lines: int | None = None) -> list[str]:
        if max_lines is not None and max_lines <= 0:
            return []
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
                lines = data.splitlines(keepends=True)
                if max_lines is not None and len(lines) > max_lines:
                    data = "".join(lines[:max_lines])
                    fh.seek(self.pos)
                    fh.read(len(data))
                self.pos = fh.tell()
        except OSError:
            return []
        return data.splitlines()


class LogCollector:
    """Collects newly written system, watched-file, journal, and container logs."""

    def __init__(self, watch_logs: list[str]):
        paths = list(dict.fromkeys(watch_logs))
        if platform.system() == "Linux":
            paths.extend(path for path in ("/var/log/syslog", "/var/log/messages") if path not in paths)
        self.tailers = [(path, FileTailer(path)) for path in paths]
        self.journal_cursor = None
        self.journal_available = platform.system() == "Linux" and shutil.which("journalctl") is not None
        self.journal_fallback_since = time.time()
        self.docker_available = shutil.which("docker") is not None
        self.last_docker_check = time.time()
        if self.journal_available:
            self.journal_cursor = self._initialize_journal_cursor()

    @staticmethod
    def _initialize_journal_cursor() -> str | None:
        output = _command_output(["journalctl", "-n", "0", "--show-cursor"])
        if output is None:
            return None
        match = re.search(r"^-- cursor: (.+)$", output, re.MULTILINE)
        return match.group(1).strip() if match else None

    @staticmethod
    def _log_record(source: str, line: str) -> dict:
        return {
            "kind": "log",
            "ts": now_iso(),
            "source": source[:120],
            "level": detect_level(line),
            "message": line[:500],
        }

    def poll(self) -> list[dict]:
        records = []
        for index, (path, tailer) in enumerate(self.tailers):
            remaining = MAX_LOG_LINES_PER_INTERVAL - len(records)
            sources_left = len(self.tailers) - index
            allocation = max(1, (remaining + sources_left - 1) // sources_left)
            for line in tailer.read_new_lines(max_lines=allocation):
                records.append(self._log_record(Path(path).name, line))
                if len(records) >= MAX_LOG_LINES_PER_INTERVAL:
                    return records

        if self.journal_available:
            fallback_query = self.journal_cursor is None
            if self.journal_cursor is None:
                since = self.journal_fallback_since
                command = [
                    "journalctl", "--since", f"@{since}", "-o", "short-iso",
                    "--no-pager", "-n", str(MAX_LOG_LINES_PER_INTERVAL - len(records)), "--show-cursor",
                ]
            else:
                command = [
                    "journalctl", f"--after-cursor={self.journal_cursor}", "-o", "short-iso",
                    "--no-pager", "-n", str(MAX_LOG_LINES_PER_INTERVAL - len(records)), "--show-cursor",
                ]
            output = _command_output(command)
            if output is not None:
                if fallback_query:
                    self.journal_fallback_since = time.time()
                cursor = re.search(r"^-- cursor: (.+)$", output, re.MULTILINE)
                if cursor:
                    self.journal_cursor = cursor.group(1).strip()
                for line in output.splitlines():
                    if line.startswith("-- cursor:") or line == "-- No entries --":
                        continue
                    records.append(self._log_record("journal", line))
                    if len(records) >= MAX_LOG_LINES_PER_INTERVAL:
                        return records

        if self.docker_available and len(records) < MAX_LOG_LINES_PER_INTERVAL:
            since = self.last_docker_check
            self.last_docker_check = time.time()
            containers_output = _command_output(["docker", "ps", "--format", "{{.Names}}"])
            if containers_output is not None:
                for container in (line.strip() for line in containers_output.splitlines() if line.strip()):
                    remaining = MAX_LOG_LINES_PER_INTERVAL - len(records)
                    if remaining <= 0:
                        break
                    output = _command_output([
                        "docker", "logs", "--since", str(since), "--timestamps",
                        "--tail", str(min(50, remaining)), container,
                    ])
                    if output is None:
                        continue
                    for line in output.splitlines()[-50:]:
                        records.append(self._log_record(f"docker:{container}", line))
                        if len(records) >= MAX_LOG_LINES_PER_INTERVAL:
                            break
        return records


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
        try:
            self.last_disk_io = psutil.disk_io_counters()
        except _PSUTIL_UNAVAILABLE:
            self.last_disk_io = None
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

    @staticmethod
    def _cpu_temperature() -> float | None:
        try:
            sensors = psutil.sensors_temperatures()
        except _PSUTIL_UNAVAILABLE + (AttributeError,):
            return None
        if not isinstance(sensors, dict):
            return None
        readings = [
            reading.current
            for name, entries in sensors.items()
            for reading in entries
            if re.search(r"cpu|core|package", f"{name} {reading.label}", re.IGNORECASE)
            and reading.current is not None
            and math.isfinite(reading.current)
        ]
        return round(max(readings), 1) if readings else None

    @staticmethod
    def _battery_percent() -> float | None:
        try:
            battery = psutil.sensors_battery()
        except _PSUTIL_UNAVAILABLE + (AttributeError,):
            return None
        return (round(battery.percent, 1)
                if battery and battery.percent is not None and math.isfinite(battery.percent) else None)

    def collect(self) -> dict:
        now = time.time()
        net = psutil.net_io_counters()
        elapsed = max(now - self.last_time, 0.001)
        net_in = (net.bytes_recv - self.last_net.bytes_recv) / 1024 / elapsed
        net_out = (net.bytes_sent - self.last_net.bytes_sent) / 1024 / elapsed
        self.last_net, self.last_time = net, now
        try:
            disk_io = psutil.disk_io_counters()
        except _PSUTIL_UNAVAILABLE:
            disk_io = None
        disk_read_kbps = disk_write_kbps = None
        if disk_io is not None and self.last_disk_io is not None:
            disk_read_kbps = max(0.0, disk_io.read_bytes - self.last_disk_io.read_bytes) / 1024 / elapsed
            disk_write_kbps = max(0.0, disk_io.write_bytes - self.last_disk_io.write_bytes) / 1024 / elapsed
        self.last_disk_io = disk_io
        top = self._top_processes()
        try:
            cpu_per_core = [round(value, 1) for value in psutil.cpu_percent(percpu=True)]
        except _PSUTIL_UNAVAILABLE:
            cpu_per_core = []
        return {
            "kind": "metrics",
            "cpu": round(psutil.cpu_percent(None), 1),
            "cpu_per_core": cpu_per_core,
            "mem": round(psutil.virtual_memory().percent, 1),
            "disk": round(psutil.disk_usage(self.disk_path).percent, 1),
            "net_in": round(max(net_in, 0.0), 1),
            "net_out": round(max(net_out, 0.0), 1),
            "disk_read_kbps": round(disk_read_kbps, 1) if disk_read_kbps is not None else None,
            "disk_write_kbps": round(disk_write_kbps, 1) if disk_write_kbps is not None else None,
            "temp_c": self._cpu_temperature(),
            "battery_percent": self._battery_percent(),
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
        self.pending_inventory = None

    def _post(self, records: list[dict], inventory: dict | None = None) -> bool:
        body = {
            "agent_version": AGENT_VERSION,
            "hostname": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()}",
            "system": SYSTEM_INFO,
            "records": records,
        }
        if inventory is not None:
            body["inventory"] = inventory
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

    def send(self, records: list[dict], inventory: dict | None = None) -> None:
        if not records:
            return
        if inventory is not None:
            self.pending_inventory = inventory
        if self._post(records, self.pending_inventory):
            self.pending_inventory = None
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
    log_collector = LogCollector(args.watch_log)
    last_inventory_sent = 0.0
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
            records.extend(log_collector.poll())
            if auth:
                for ev in auth.poll():
                    ev.update({"kind": "auth", "ts": now_iso()})
                    records.append(ev)
            inventory = None
            if started - last_inventory_sent >= 60:
                inventory = collect_inventory()
                last_inventory_sent = started
            sender.send(records, inventory=inventory)
            logins = sum(1 for r in records if r["kind"] == "auth")
            print(f"[agent] {datetime.now():%H:%M:%S} cpu={metric['cpu']}% mem={metric['mem']}% "
                  f"disk={metric['disk']}% resp={metric['resp_ms']}ms errors/min={metric['error_count']} "
                  f"logins={logins}", flush=True)
            time.sleep(max(0.0, args.interval - (time.time() - started)))
    except KeyboardInterrupt:
        print("\n[agent] stopped")


if __name__ == "__main__":
    main()
