#!/bin/sh
# Run in an extracted LightFlow bundle. Never opens a camera or a UART.
set -eu
cd "$(dirname "$0")"
case "${1:-}" in
    ""|--verify) target=verify ;;
    --self-test|--model-test) target=$1 ;;
    *) echo "Usage: sh bundle_check.sh [--verify|--self-test|--model-test]" >&2; exit 2 ;;
esac
sha256sum -c SHA256SUMS
if [ "$target" = verify ]; then exit 0; fi
if [ "$(uname -m)" != riscv64 ]; then
    echo 'Need a RISC-V 64-bit Linux system for this test.' >&2
    exit 3
fi
case "${2:-}" in
    musl) loader=/lib/ld-musl-riscv64.so.1 ;;
    glibc) loader=/lib/ld-linux-riscv64-lp64d.so.1 ;;
    *) echo "Specify musl or glibc after the test option." >&2; exit 2 ;;
esac
prog=./huashan/lightflow-$2
if [ ! -x "$loader" ] || [ ! -x "$prog" ]; then
    echo "Check the interpreter ($loader) and executable permission ($prog)." >&2
    exit 4
fi
"$prog" --self-test
if [ "$target" = --model-test ]; then
    for precision in bf16 int8; do
        echo "Checking $precision with a synthetic gray input"
        report=$("$prog" --check "huashan/lightflow_cv181x_$precision.cvimodel" huashan/empty.rgb 640 360)
        printf '%s\n' "$report" | grep -Fx 'LF_RESULT 0 0 0 0 0 0 0 0 dry'
    done
fi
