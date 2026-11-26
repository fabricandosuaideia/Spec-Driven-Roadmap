"""A fake gate whose FIRST run is slow (a cold start: caches, imports) and every later run fast, whatever SDR_TEST_WORKERS says.
usage: fake-gate-cold-start.py <marker-file> <slow-seconds> <fast-seconds>   (the marker file's existence is what tells a later run it is not the first)"""
import os
import sys
import time

marker, slow, fast = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
first = not os.path.exists(marker)
if first:
    with open(marker, "w") as f:
        f.write("ran\n")
time.sleep(slow if first else fast)
