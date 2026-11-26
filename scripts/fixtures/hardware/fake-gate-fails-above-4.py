"""A fake gate that shares something it does not isolate: with more than 4 workers it fails (exit 3), otherwise it takes base / N seconds.
usage: fake-gate-fails-above-4.py <base-seconds> [<marker-file>]"""
import os
import sys
import time

base = float(sys.argv[1]) if len(sys.argv) > 1 else 0.4
if len(sys.argv) > 2:
    with open(sys.argv[2], "a") as f:
        f.write("run workers=%s\n" % os.environ.get("SDR_TEST_WORKERS", "unset"))
n = int(os.environ.get("SDR_TEST_WORKERS", "1"))
if n > 4:
    sys.exit(3)
time.sleep(base / n)
