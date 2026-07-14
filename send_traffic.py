"""Load generator: POST randomized transactions to the orchestrator in a loop.

Deliberately NOT instrumented — leaving the caller uninstrumented means the
orchestrator's own span is the trace root, so you get exactly one clean trace
per request.

  python send_traffic.py            # run until Ctrl+C
  python send_traffic.py -n 50      # send 50 then stop
  python send_traffic.py --delay 1  # 1s between requests
"""
import argparse
import time

import httpx
import numpy as np

from common import ORCHESTRATOR_PORT, random_transaction

URL = f"http://127.0.0.1:{ORCHESTRATOR_PORT}/score"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", "--count", type=int, default=0,
                    help="number of requests (0 = until Ctrl+C)")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
    args = ap.parse_args()

    rng = np.random.default_rng()
    sent = 0
    print(f"Sending traffic to {URL}  (Ctrl+C to stop)\n")
    try:
        with httpx.Client(timeout=10.0) as client:
            while args.count == 0 or sent < args.count:
                r = client.post(URL, json={"features": random_transaction(rng)})
                r.raise_for_status()
                data = r.json()
                sent += 1
                print(f"[{sent:04d}] decision={data['decision']:<5s} "
                      f"votes={data['fraud_votes']}/{data['total_votes']} "
                      f"avg_prob={data['avg_fraud_probability']:.3f}")
                time.sleep(args.delay)
    except KeyboardInterrupt:
        pass
    print(f"\nSent {sent} requests.")


if __name__ == "__main__":
    main()
