"""Use REAL memory until the machine reaches a target percentage (for the demo).

    python scripts/memory_load.py --percent 92 --seconds 60

Memory is allocated in steps of 100 MB and released when the script ends.
It never goes above 96 % to keep the machine safe.
"""
import argparse
import time

import psutil

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--percent", type=float, default=92)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--step-mb", type=int, default=100)
    ap.add_argument("--step-seconds", type=float, default=0.5, help="Pause between steps (bigger = slower rise)")
    args = ap.parse_args()
    target = min(args.percent, 96)
    blocks = []
    print(f"Raising memory use to {target}% ...")
    try:
        while psutil.virtual_memory().percent < target:
            blocks.append(bytearray(args.step_mb * 1024 * 1024))
            print(f"  {psutil.virtual_memory().percent:.1f}% used", end="\r")
            time.sleep(args.step_seconds)
        print(f"\nHolding {len(blocks) * args.step_mb} MB for {args.seconds} s. Ctrl+C to stop.")
        time.sleep(args.seconds)
    except KeyboardInterrupt:
        pass
    finally:
        blocks.clear()
        print("Memory released.")
