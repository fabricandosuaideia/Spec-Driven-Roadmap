#!/usr/bin/env bash
# The feature gate: every test of the project.
cd "$(dirname "$0")" && python3 -m unittest discover -s tests -t . -q
