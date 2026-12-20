"""Run paired comparisons on the exact same observations. Times are simulated seconds."""

from collections import Counter
import csv
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import argparse

from control import Lighting, Settings, DARK
from .scenarios import SCENES

ROOT = Path(__file__).resolve().parents[1]
RESULTS = (
    ROOT.parents[1] / "Results"
    if ROOT.parent.name == "Code" and ROOT.parents[1].name == "V1.3"
    else ROOT / "runs"
)
DELAYS = (5, 15, 30, 60, 120)
POLICIES = {"immediate": Settings("immediate")}
for name in ("delay", "vote", "adaptive"):
    for delay in DELAYS:
        POLICIES[f"{name}-{delay}"] = Settings(name, (delay,) * 3)

METRICS = (
    "duration_s",
    "false_off_events",
    "false_off_zone_s",
    "any_false_off_s",
    "entry_dark_zone_s",
    "empty_on_zone_s",
    "extra_lamp_s",
    "lamp_switches",
    "invalid_s",
    "invalid_changes",
)


def evaluate(samples, settings, *, trace=False):
    engine = Lighting(settings)
    metrics = Counter({key: 0 for key in METRICS})
    before = DARK
    # Once a zone has been lit, subsequent darkness during the same occupied
    # interval is false-off time. Initial entry delay is reported separately.
    served = [False] * 3
    intervals = []
    for at, truth, counts, dt in samples:
        d = engine.step(at, counts)
        metrics["duration_s"] += dt
        if counts is None:
            metrics["invalid_s"] += dt
            metrics["invalid_changes"] += int(before != d.mask)
        metrics["lamp_switches"] += sum(a != b for a, b in zip(before, d.mask))
        dark_any = False
        fault = [""] * 3
        for i, occupied in enumerate(truth):
            lit = d.mask[2 * i : 2 * i + 2].count("1")
            if not occupied:
                served[i] = False
                if lit:
                    metrics["empty_on_zone_s"] += dt
                    metrics["extra_lamp_s"] += lit * dt
                    fault[i] = "extra"
            elif lit:
                served[i] = True
            elif served[i]:
                metrics["false_off_zone_s"] += dt
                metrics["false_off_events"] += int(before[2 * i] == "1")
                dark_any = True
                fault[i] = "false"
            else:
                metrics["entry_dark_zone_s"] += dt
                fault[i] = "entry"
        metrics["any_false_off_s"] += dt if dark_any else 0
        before = d.mask
        if trace:
            values = [
                list(truth),
                None if counts is None else list(counts),
                d.mask,
                list(d.states),
                list(d.reason),
                fault,
            ]
            if intervals and intervals[-1][2:] == values:
                intervals[-1][1] = at + dt
            else:
                intervals.append([at, at + dt, *values])
    return dict(metrics), intervals


def save_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def rank(row):
    return (
        row["false_off_zone_s"],
        row["false_off_events"],
        row["entry_dark_zone_s"],
        row["empty_on_zone_s"],
        row["lamp_switches"],
    )


def compare(out):
    out.mkdir(parents=True, exist_ok=True)
    scenarios = [asdict(scene) for scene in SCENES]
    (out / "scenarios.json").write_text(
        json.dumps(scenarios, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    results = []
    summary = []
    hashes = {}
    timelines = {}
    for hz in (2, 4, 8):
        for scene in SCENES:
            samples = tuple(scene.samples(hz))
            hashes[f"{hz}-{scene.name}"] = hashlib.sha256(json.dumps(samples).encode()).hexdigest()
            timelines[f"{hz}-{scene.name}"] = {}
            for name, cfg in POLICIES.items():
                m, segments = evaluate(samples, cfg, trace=True)
                results.append(
                    dict(scenario=scene.name, group=scene.group, hz=hz, strategy=name, **m)
                )
                timelines[f"{hz}-{scene.name}"][name] = segments
        for group in ("reference", "selection", "stress"):
            for name in POLICIES:
                rows = [
                    r for r in results if (r["group"], r["hz"], r["strategy"]) == (group, hz, name)
                ]
                summary.append(
                    dict(
                        group=group,
                        hz=hz,
                        strategy=name,
                        scenarios=len(rows),
                        **{k: sum(r[k] for r in rows) for k in METRICS},
                    )
                )
    ranking = sorted((r for r in summary if r["group"] == "selection" and r["hz"] == 4), key=rank)
    winner = ranking[0]["strategy"]
    save_csv(out / "per-scene.csv", results)
    save_csv(out / "comparison.csv", summary)
    data = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "kind": "scripted observations and truth, simulated clock",
        "selected": winner,
        "policies": {name: asdict(p) for name, p in POLICIES.items()},
        "scenes": scenarios,
        "sample_hashes": hashes,
        "details": results,
        "summary": summary,
        "timelines": timelines,
    }
    (out / "results.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    template = Path(__file__).with_name("review.html")
    if template.exists():
        page = template.read_text(encoding="utf-8").replace(
            "@@DATA@@",
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
        )
        (out / "策略对照.html").write_text(page, encoding="utf-8")
    print("Scenes", len(SCENES), "policy trials", len(results), "selection at 4 Hz", winner)
    for r in ranking:
        print(r["strategy"], r["false_off_events"], r["false_off_zone_s"], r["empty_on_zone_s"])
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="重放相同的模拟输入，优先减少有人区误关时长。")
    parser.add_argument("--out", type=Path, default=RESULTS / "comparison")
    args = parser.parse_args()
    compare(args.out)
