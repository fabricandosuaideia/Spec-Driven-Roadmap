"""A fake gate that ignores SDR_TEST_WORKERS: it always takes the same time.
usage: fake-gate-ignores.py <seconds> [<marker-file>]"""
import os
import sys
import time

if len(sys.argv) > 2:
    with open(sys.argv[2], "a") as f:
        f.write("run workers=%s\n" % os.environ.get("SDR_TEST_WORKERS", "unset"))
time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 0.3)
