"""Predefined paired comparisons of the previous controller and the bounded alternative."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

from control import Settings
from .compare import RESULTS, METRICS, evaluate, save_csv
from .scenarios import SCENES

CONFIGS = {
    "immediate": Settings("immediate"),
    "fixed60": Settings("delay"),
    "legacy60": Settings("adaptive"),
    "v2-60": Settings("adaptive-v2"),
    "fixed75": Settings("delay", (75,) * 3),
    "fixed90": Settings("delay", (90,) * 3),
    "fixed120": Settings("delay", (120,) * 3),
}


def randomized(seed, hz):
    """Independent timing perturbations, not fitted to any actual classroom."""
    rng = random.Random(seed)
    zones = []
    for _ in range(3):
        start = rng.randint(1, 20)
        miss = start + rng.randint(1, 75)
        recover = miss + rng.choice(
            (1, 3, 5, 10, 15, 30, 45, 50, 60, 70, 80, 90, 105, 120, 135, 150)
        )
        leave = recover + rng.randint(1, 30)
        zones.append((start, miss, recover, leave))
    outage = rng.randint(10, 180) if seed % 3 == 0 else -20
    end = max(z[3] for z in zones) + 165
    for i in range(end * hz):
        t = i / hz
        truth = tuple(int(start <= t < leave) for start, _, _, leave in zones)
        observed = []
        for j, (start, miss, recover, leave) in enumerate(zones):
            # Independently vary complete misses, a repeated brief dropout and an isolated false positive.
            hidden = miss <= t < recover or (seed + j) % 2 == 0 and recover + 5 <= t < recover + 7
            spurious = (seed + j) % 5 == 0 and leave + 8 <= t < leave + 8.5
            observed.append(int((truth[j] and not hidden) or spurious))
        yield t, truth, None if outage <= t < outage + 5 else tuple(observed), 1 / hz


def summarize(rows, by):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in by)].append(row)
    return [
        dict(
            **dict(zip(by, key)),
            scenarios=len(all_rows),
            **{field: round(sum(r[field] for r in all_rows), 6) for field in METRICS},
        )
        for key, all_rows in groups.items()
    ]


def delay_study(out):
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for hz in (2, 4, 8):
        cases = [(s.name, s.group, s.samples(hz)) for s in SCENES]
        # These are additional synthetic stress tests. The three sample rates share the same truth.
        cases.extend(
            (str(seed), "randomized", randomized(seed, hz)) for seed in range(13001, 13049)
        )
        for name, group, frames in cases:
            samples = list(frames)
            digest = hashlib.sha256(json.dumps(samples).encode()).hexdigest()
            for policy, cfg in CONFIGS.items():
                m, _ = evaluate(samples, cfg)
                rows.append(
                    dict(group=group, hz=hz, case=name, policy=policy, signals_sha256=digest, **m)
                )
    agg = summarize(rows, ("group", "hz", "policy"))
    save_csv(out / "delay-per-case.csv", rows)
    save_csv(out / "delay-summary.csv", agg)
    print(
        "Delay trials",
        len(rows),
        "observation changes on invalid inputs",
        sum(r["invalid_changes"] for r in rows),
    )
    return agg


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=RESULTS / "v1.3.1" / "adaptive")
    delay_study(parser.parse_args().out)
