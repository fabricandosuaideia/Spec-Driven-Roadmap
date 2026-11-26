"""A fake gate whose time falls as SDR_TEST_WORKERS rises, up to 8: duration = base / min(N, 8) seconds (an unset variable counts as 1).
usage: fake-gate-scaling.py <base-seconds> [<marker-file>]   (the marker file gets one line per run)"""
import os
import sys
import time

base = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
if len(sys.argv) > 2:
    with open(sys.argv[2], "a") as f:
        f.write("run workers=%s\n" % os.environ.get("SDR_TEST_WORKERS", "unset"))
n = int(os.environ.get("SDR_TEST_WORKERS", "1"))
time.sleep(base / min(n, 8))
