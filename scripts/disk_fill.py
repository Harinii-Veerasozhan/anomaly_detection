"""Fill the disk SLOWLY with a real temporary file, to demonstrate the early warning.

    python scripts/disk_fill.py --mb-per-step 300 --step-seconds 10 --max-gb 6

The detector sees disk usage rising in a straight line and predicts when it will reach
the limit. The file is deleted when the script stops (Ctrl+C) or reaches --max-gb.
It refuses to leave less than 2 GB free.
"""
import argparse
import os
import shutil
import time
from pathlib import Path

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default="/tmp/anomaly_disk_fill.bin")
    ap.add_argument("--mb-per-step", type=int, default=300)
    ap.add_argument("--step-seconds", type=float, default=10)
    ap.add_argument("--max-gb", type=float, default=6)
    ap.add_argument("--keep-seconds", type=int, default=120, help="Hold the file this long after the last step")
    args = ap.parse_args()
    path = Path(args.path)
    chunk = os.urandom(1024 * 1024)
    written = 0
    print(f"Writing {args.mb_per_step} MB every {args.step_seconds} s to {path} (max {args.max_gb} GB). Ctrl+C to stop.")
    try:
        with open(path, "wb") as fh:
            while written < args.max_gb * 1024:
                usage = shutil.disk_usage(path.parent)
                if usage.free < 2 * 1024**3:
                    print("\nLess than 2 GB free: stopping.")
                    break
                for _ in range(args.mb_per_step):
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
                written += args.mb_per_step
                print(f"  wrote {written / 1024:.1f} GB, disk {usage.used / usage.total:.1%} used", end="\r")
                time.sleep(args.step_seconds)
        print(f"\nHolding the file for {args.keep_seconds} s...")
        time.sleep(args.keep_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        path.unlink(missing_ok=True)
        print("\nTemporary file deleted.")
