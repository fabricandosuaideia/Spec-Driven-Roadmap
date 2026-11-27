#!/usr/bin/env bash
# The feature gate: the whole suite.
cd "$(dirname "$0")" && python3 -m unittest discover -s tests -t . -q
