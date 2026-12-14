# Monitoring agent

`agent.py` runs on any machine you want to watch. It reads that machine's **real** CPU, memory, disk,
network, busiest processes, response time, error logs and login attempts, and sends them to the server every 2 seconds.

## 1. Get an API key

Log in to the dashboard as an admin, open **Hosts → Add host**, enter a name (for example `my-laptop`)
and copy the API key. It is shown only once.

## 2. Install

Needs Python 3.9 or newer. Only two small packages:

```bash
pip install -r requirements.txt
```

## 3. Run

**Inside the Codespace** (monitors the Codespace machine itself):

```bash
python agent/agent.py --server http://localhost:3000 --api-key <KEY> --watch-log logs/backend.log
```

**On your laptop** (monitors your laptop):

1. In the Codespace **Ports** tab, right-click port **3000** → **Port Visibility** → **Public**.
2. Copy the forwarded address, e.g. `https://<codespace-name>-3000.app.github.dev`.
3. Run:

```bash
# Windows (open PowerShell "Run as Administrator" so login events can be read)
python agent.py --server https://<codespace-name>-3000.app.github.dev --api-key <KEY>

# Linux (sudo so /var/log/auth.log can be read)
sudo python3 agent.py --server https://<codespace-name>-3000.app.github.dev --api-key <KEY>
```

## Options

| Option | Meaning |
| --- | --- |
| `--interval 2` | Seconds between readings |
| `--check-url URL` | Measure the response time of this URL (default: server `/api/health`) |
| `--no-check-url` | Do not measure response time |
| `--watch-log FILE` | Count ERROR / CRITICAL / FATAL / Traceback lines in this file (repeatable) |
| `--no-auth` | Do not read login logs |
| `--no-journal-errors` | Do not count `journalctl -p err` lines (Linux) |

If the server cannot be reached, readings are saved to `agent_buffer.jsonl` and sent when it is back.
