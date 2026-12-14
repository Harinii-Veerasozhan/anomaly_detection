"""Create REAL CPU load on this machine for a while (for the demo).

    python scripts/cpu_load.py --seconds 90
"""
import argparse
import multiprocessing as mp
import time


def burn(stop_at: float) -> None:
    x = 0
    while time.time() < stop_at:
        x = (x * 1103515245 + 12345) % 2147483647


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=90)
    ap.add_argument("--cores", type=int, default=mp.cpu_count())
    args = ap.parse_args()
    stop_at = time.time() + args.seconds
    print(f"Loading {args.cores} core(s) at 100% for {args.seconds} s. Press Ctrl+C to stop early.")
    procs = [mp.Process(target=burn, args=(stop_at,)) for _ in range(args.cores)]
    for p in procs:
        p.start()
    try:
        for p in procs:
            p.join()
    except KeyboardInterrupt:
        for p in procs:
            p.terminate()
    print("Done.")
