#!/usr/bin/env bash
# CC must target the board's libc ABI. No device access.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
export PYTHONPATH="$root:${PYTHONPATH:-}"
: "${CVI_INCLUDE:?Set CVI_INCLUDE to the directory containing the SDK cviruntime.h}"
out=$1
layout=${2:-"$root/edge/example-room.json"}
test -f "$CVI_INCLUDE/cviruntime.h"
mkdir -p "$out"
python3 -B -m edge.build_config "$layout" "$out/profile.h"
"${CC:-cc}" -std=gnu11 -O2 -Wall -Wextra -Werror -I"$out" -I"$CVI_INCLUDE" \
    -I"$root/firmware/main" "$root/edge/native/lightflow.c" -ldl -lm -o "$out/lightflow"
file "$out/lightflow"
