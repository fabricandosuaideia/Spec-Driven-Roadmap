#!/bin/sh
# usage (cwd = the worktree root): sh scripts/fixtures/hardware/with-stub.sh <script.py> [args...]
# Runs scripts/<script.py> from a COPY of scripts/ in which sdrlib.py is the lane-H kernel stub. A PYTHONPATH stub would lose:
# the bootstrap block puts the script's own directory first on sys.path, where K's placeholder (later the real library) sits.
# Exit code = the child's. Only the directory this script made is removed.
set -u
mkdir -p .scratch
t=$(mktemp -d .scratch/h-stub.XXXXXX) || exit 2
cp -R scripts "$t/scripts" || exit 2
cp scripts/fixtures/hardware/kernel-stub/sdrlib.py "$t/scripts/sdrlib.py" || exit 2
s=$1
shift
python3 "$t/scripts/$s" "$@"
rc=$?
python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$t"
exit $rc
