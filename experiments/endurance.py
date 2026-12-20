"""Accelerated control-only replay, checked against a closed-form schedule."""

import argparse
import json
from pathlib import Path
from time import perf_counter, sleep

from communication.temporal import TemporalController
from control import Settings
from simulator import Simulator
from .compare import RESULTS


def replay(cycles):
    if cycles < 1:
        raise ValueError("cycles must be positive")
    start = perf_counter()
    previous = "000000"
    transitions = acks = 0
    with Simulator() as sim:
        controller = TemporalController(
            "127.0.0.1",
            sim.tcp_port,
            sim.http_port,
            simulator=sim,
            settings=Settings("delay", (60,) * 3),
        )
        controller.heartbeat()
        for i in range(cycles * 480):
            # LF3 uses FIN as its message boundary. Bound the creation rate of short-lived
            # TCP sockets on Windows, independently of the 4 Hz simulation clock.
            wait = start + i / 60 - perf_counter()
            if wait > 0:
                sleep(wait)
            if i % 2400 == 0:
                print(f"Verified {i} commands", flush=True)
            # Each zone has a different entry; even the 10 s miss must not turn it off.
            t = i % 480 / 4
            ages = [t - offset for offset in (0, 7, 14)]
            counts = tuple(int(0 <= a < 35 and not 8 <= a < 18) for a in ages)
            expected = "".join("11" if 0 <= a < 95 else "00" for a in ages)
            state = controller.apply_at(counts, i / 4, perf_counter())
            if (
                state.get("error_type")
                or state.get("lamp_states") != expected
                or state.get("ack") != 1
            ):
                raise AssertionError((i, expected, state))
            transitions += int(previous != expected)
            previous = expected
            acks += 1
        final = sim.status()
        if final["seq"] != acks + 1 or transitions != 6 * cycles or previous != "000000":
            raise AssertionError("Unexpected frame or transition count")
    return dict(
        kind="accelerated control replay over loopback TCP, no video inference",
        hz=4,
        cycles=cycles,
        simulated_seconds=cycles * 120,
        wall_seconds=round(perf_counter() - start, 3),
        valid_commands=acks,
        acks=acks,
        heartbeats=1,
        transitions=transitions,
        errors=0,
        final_mask=previous,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cycles", type=int, default=60)
    p.add_argument("--out", type=Path, default=RESULTS / "endurance.json")
    args = p.parse_args()
    report = json.dumps(replay(args.cycles), indent=2)
    print(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report + "\n", encoding="utf-8")
