"""PC-only inference -> UART over PTY -> firmware control -> ACK, using a virtual clock."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import pty
import subprocess as sp
from uart_replay import read_line


def run(directory, binary, precision):
    master, slave = pty.openpty()
    path = os.ttyname(slave)
    model = directory / f"lightflow_cv181x_{precision}.cvimodel"
    meta = json.loads(model.with_suffix(".check.json").read_text())
    checks = json.loads((directory / "samples.json").read_text())["checks"]
    assert len(checks) == len(meta["checks"])
    assert hashlib.sha256(model.read_bytes()).hexdigest() == meta["sha256"]
    for i, row in enumerate(meta["checks"]):
        shape = checks[i]["rect"][2:]
        dry = sp.run(
            [
                binary / "lf_sim",
                "--check",
                model,
                directory / "checks" / f"{i:03}.rgb",
                *map(str, shape),
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=60,
        )
        data = row["cvi"]
        fields = [row["cvi_boxes"], data["outside"], *data["counts"]]
        assert (
            "LF_RESULT " + " ".join(map(str, fields)) + " dry" in dry.stdout.splitlines()
        ), dry.stdout
    print("PASS", precision, len(checks), "C inference results match Python CVI counts and zones")
    idx = next(
        (
            i
            for i, row in enumerate(meta["checks"])
            if 0 < sum(n > 0 for n in row["cvi"]["counts"]) < 6
        ),
        None,
    )
    if idx is None:
        raise ValueError("Include a test image with 1–5 occupied zones")
    w, h = checks[idx]["rect"][2:]
    frame = (directory / "checks" / f"{idx:03}.rgb").read_bytes()
    expected = "".join(str(int(x > 0)) for x in meta["checks"][idx]["cvi"]["counts"])
    assert len(frame) == w * h * 3
    with (
        sp.Popen([binary / "lf_peer", "--peer"], stdin=sp.PIPE, stdout=sp.PIPE) as board,
        sp.Popen(
            [binary / "lf_sim", "--pty-test", model, path], stdin=sp.PIPE, stdout=sp.PIPE
        ) as edge,
    ):
        try:

            def serve(ms, kind):
                for prefix in (b"Q5", kind):
                    msg = read_line(master)
                    assert msg.startswith(prefix), msg
                    board.stdin.write(str(ms).encode() + b" " + msg)
                    board.stdin.flush()
                    ack = read_line(board.stdout.fileno())
                    assert not ack.startswith(b"N5")
                    os.write(master, ack)
                assert expected.encode() in ack

            cases = [
                (99000, frame, b"V5"),
                (99000, frame, b"F5"),
                (90000, frame, b"F5"),
                (100001, frame, b"F5"),
                (99999, bytes(len(frame)), b"F5"),
                (100000, b"\x22\x44\x66" * (w * h), b"F5"),
                (None, None, b"F5"),
            ]
            for i, (timestamp, pixels, kind) in enumerate(cases):
                data = f"RGB1 {timestamp} {w} {h}\n".encode() + pixels if timestamp else b"FAULT\n"
                edge.stdin.write(data)
                edge.stdin.flush()
                serve(1000 * i, kind)
            edge.stdin.close()
            log = edge.stdout.read().decode()
            assert (
                edge.wait(timeout=4) == 0
                and f" {expected}\n" in log
                and log.count("LF_HOLD " + expected) == len(cases) - 1
            ), log
            print(
                "PASS",
                precision,
                "CVI C model, live sender on PTY and virtual MCU time",
                expected,
                "held on duplicate, stale, future, black, solid color and fault",
            )
        finally:
            board.stdin.close()
            if edge.poll() is None:
                edge.kill()
            os.close(master)
            os.close(slave)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("bin", type=Path)
    a = p.parse_args()
    for precision in ("int8", "bf16"):
        run(a.directory, a.bin, precision)
