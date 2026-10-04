#!/usr/bin/env bash
# Run the device simulator in the tools container (only Docker needed).
# All arguments are passed to tools/simulator/simulator.py, e.g.:
#
#   scripts/simulate.sh --count 5 --interval 2
#   scripts/simulate.sh --host 192.168.1.50 --duration 60
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
run_tools python tools/simulator/simulator.py "$@"
