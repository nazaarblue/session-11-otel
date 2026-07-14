"""Minimal end-to-end check: score one transaction and assert a valid response.

Requires the services to be running (python run_all.py). Exits non-zero on failure.
"""
import sys

import httpx
import numpy as np

from common import ORCHESTRATOR_PORT, random_transaction

URL = f"http://127.0.0.1:{ORCHESTRATOR_PORT}/score"


def main():
    features = random_transaction(np.random.default_rng(0))
    r = httpx.post(URL, json={"features": features}, timeout=10.0)
    r.raise_for_status()
    data = r.json()
    assert data["decision"] in ("fraud", "legit"), data
    assert data["total_votes"] == 3, f"expected all 3 models to vote, got: {data}"
    print("SMOKE OK:", data)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print("SMOKE FAILED:", exc, file=sys.stderr)
        sys.exit(1)
