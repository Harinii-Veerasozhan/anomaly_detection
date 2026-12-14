"""Make REAL failed login attempts against the dashboard (brute-force demo).

    python scripts/failed_logins.py --server http://localhost:3000 --count 15

Each attempt goes through the real login endpoint and is recorded as a real failed login
for the host 'dashboard'. More than 10 in a minute raises a HIGH alert.
"""
import argparse
import time

import requests

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://localhost:3000")
    ap.add_argument("--count", type=int, default=15)
    ap.add_argument("--email", default="admin@example.com")
    ap.add_argument("--delay", type=float, default=1.0)
    args = ap.parse_args()
    url = args.server.rstrip("/") + "/api/auth/login"
    for i in range(1, args.count + 1):
        r = requests.post(url, json={"email": args.email, "password": f"wrong-password-{i}"}, timeout=10)
        print(f"attempt {i:2d}: HTTP {r.status_code}")
        time.sleep(args.delay)
    print("Done. Check the dashboard: Live Alerts and Login Activity.")
