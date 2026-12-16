# Monitoring agent

`agent.py` reads the **real** CPU, memory, disk,
network, busiest processes, response time, error logs and login attempts, and sends them to the server every 2 seconds.

## Automatic setup

Run `bash run.sh`. It detects and registers the current machine, creates its agent key,
and starts the agent automatically. No machine name or key needs to be entered.

## Standalone use

For standalone runs, install Python 3.9 or newer and the two small packages:

```bash
pip install -r requirements.txt
```

The agent accepts `--server` and `--api-key` when launched directly.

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
