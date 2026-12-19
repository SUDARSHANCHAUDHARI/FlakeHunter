#!/usr/bin/env python3
"""A deliberately flaky test script for trying FlakeHunter.

It fails about 30% of the time (set FLAKY_RATE between 0 and 1 to change that)
and prints one of two different errors, like a real race condition would.
Set FLAKY_SEED to make the run repeatable.

    python3 flakehunter.py -n 20 -j 4 -- python3 examples/flaky_demo.py
"""

import os
import random
import sys
import time

rate = float(os.environ.get("FLAKY_RATE", "0.3"))
seed = os.environ.get("FLAKY_SEED")
rng = random.Random(int(seed)) if seed else random.Random()

time.sleep(rng.uniform(0.02, 0.15))
print("running test_checkout_total ...")

if rng.random() < rate:
    wait_ms = rng.randint(100, 900)
    if rng.random() < 0.5:
        print("AssertionError: expected total 42.00 but cart was still loading after %d ms" % wait_ms, file=sys.stderr)
    else:
        print("TimeoutError: payment widget did not appear within %d ms" % wait_ms, file=sys.stderr)
    sys.exit(1)

print("ok")
