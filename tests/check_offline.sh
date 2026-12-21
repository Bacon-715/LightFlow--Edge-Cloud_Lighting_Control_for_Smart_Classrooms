#!/usr/bin/env bash
# Linux only. Uses a PTY, host binaries and optionally the CVI PC simulator.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
export PYTHONPATH="$root:${PYTHONPATH:-}"
out=$1
mkdir -p "$out"
python3 -B -m edge.build_config "$root/edge/example-room.json" "$out/profile.h"
flags=(-Wall -Wextra -Werror -O2 -I"$root/firmware/main" -I"$root/edge/native" -I"$out")
g++ -std=c++17 "${flags[@]}" "$root/tests/offline_host.cpp" -o "$out/lf_peer"
gcc -std=gnu11 "${flags[@]}" "$root/tests/uart_sender.c" -o "$out/lf_sender"
gcc -std=gnu11 "${flags[@]}" "$root/tests/capture_host.c" -o "$out/lf_capture"
"$out/lf_capture"
"$out/lf_peer"
if [[ $# == 1 ]]; then
    python3 -B "$root/tests/uart_replay.py" "$out"
    exit
fi
: "${CVI_INCLUDE:?Set CVI_INCLUDE to your SDK include directory}"
python3 -B "$root/tests/uart_replay.py" "$out" "$2"/lightflow_cv181x_*.check.json
gcc -std=gnu11 "${flags[@]}" -I"$CVI_INCLUDE" "$root/edge/native/lightflow.c" \
    "$root/tests/simulation_clock.c" -Wl,--wrap=clock_gettime -ldl -lm -o "$out/lf_sim"
python3 -B "$root/tests/native_pair.py" "$2" "$out"
