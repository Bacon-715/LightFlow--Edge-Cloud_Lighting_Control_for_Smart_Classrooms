"""Linux PTY integration. Real C UART sender, real C++ light control and a virtual MCU clock."""

import argparse
import json
import os
from pathlib import Path
import pty
import select
import subprocess as sp


def read_line(fd):
    out = bytearray()
    while len(out) < 128 and select.select([fd], [], [], 45 if not out else 3)[0]:
        b = os.read(fd, 1)
        if not b:
            break
        out += b
        if b == b"\n":
            return bytes(out)
    raise TimeoutError("missing serial frame")


def run(binary, model_result=None):
    master, slave = pty.openpty()
    dev = os.ttyname(slave)
    empty = [0] * 6
    with (
        sp.Popen([binary / "lf_peer", "--peer"], stdin=sp.PIPE, stdout=sp.PIPE) as board,
        sp.Popen([binary / "lf_sender", dev], stdin=sp.PIPE, stdout=sp.PIPE) as sender,
    ):

        def tick(t, counts, corrupt=False):
            line = "F" if counts is None else " ".join(str(x) for x in counts)
            sender.stdin.write((line + "\n").encode())
            sender.stdin.flush()
            for index in range(2):
                message = read_line(master)
                if corrupt and index:
                    message = b"X" + message[1:]
                board.stdin.write(str(t).encode() + b" " + message)
                board.stdin.flush()
                os.write(master, read_line(board.stdout.fileno()))
            return read_line(sender.stdout.fileno()).strip().decode()

        try:
            if model_result:
                items = json.loads(model_result.read_text())["checks"]
                outputs = []
                for i, row in enumerate(items):
                    counts = row["cvi"]["counts"]
                    start = 62000 * i
                    actual = tick(start, counts)
                    expected = "".join("1" if n else "0" for n in counts)
                    if expected != actual:
                        raise AssertionError((i, expected, actual))
                    outputs.append(actual)
                    for sec in range(1, 62):
                        observed = tick(start + sec * 1000, empty)
                        if observed != (expected if sec <= 60 else "000000"):
                            raise AssertionError(("delay", i, sec, observed))
                print("PASS replay", model_result.name, len(items), outputs)
            else:
                lit = "100110"
                assert tick(0, [1, 0, 0, 1, 2, 0]) == lit
                for t in range(1, 60):
                    assert tick(t * 1000, empty) == lit
                assert tick(60000, None) == lit
                assert tick(61000, empty) == lit
                assert tick(62000, empty, True) == "REJECTED"
                for t in range(63, 123):
                    assert tick(t * 1000, empty) == lit
                assert tick(123000, empty) == "000000"
                assert tick(124000, [0, 2, 0, 0, 0, 0]) == "010000"
                assert tick(125000, empty) == "010000"
                assert tick(200000, empty) == "010000"
                print("PASS 127 UART cycles, including fault, bad CRC, recovery and 75s gap")
        finally:
            sender.stdin.close()
            board.stdin.close()
            os.close(master)
            os.close(slave)
        assert sender.wait(timeout=2) == board.wait(timeout=2) == 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("bin", type=Path)
    p.add_argument("models", type=Path, nargs="*")
    args = p.parse_args()
    run(args.bin)
    for path in args.models:
        run(args.bin, path)
