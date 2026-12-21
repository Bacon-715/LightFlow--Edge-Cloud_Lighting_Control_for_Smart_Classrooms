"""LF4 synthetic truth, reproducible wiring tests and a portable viewer."""

import argparse
from pathlib import Path
import csv
from itertools import product
import json
import math
import random

from spatial.layout import STANDARD, RESULTS, load_layout, plan
from spatial.runtime import Run, settings, dump
from spatial.projection import Camera, Sensor
from spatial.studio import page_bytes
from spatial.audit import check


def save(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def validate(condition, label):
    if not condition:
        raise AssertionError(label)


def verify_six(out):
    room = load_layout()
    rows = []
    with Run(
        room,
        settings(room, "immediate"),
        directory=out / "mask-run",
        meta=dict(source="exhaustive", target="simulator"),
    ) as r:
        for k, vector in enumerate(product((0, 1), repeat=6)):
            # Ground truth is an independent row/column construction, not room.locate().
            image = [
                (0.25 + 0.5 * (j % 2), 1 - (0.5 + j // 2) / 3) for j, n in enumerate(vector) if n
            ]
            event = r.tick(k / 4, image, image=True)
            expected = "".join(map(str, vector))
            levels = "".join(map(str, r.board.status()["gpioLevels"]))
            validate(
                event["ack"] and event["mask"] == levels == expected and event["counts"] == vector,
                expected,
            )
            legacy = "".join("11" if any(vector[i : i + 2]) else "00" for i in range(0, 6, 2))
            rows.append(
                dict(
                    case=k,
                    occupied=expected,
                    mask=event["mask"],
                    readback=levels,
                    legacy=legacy,
                    extra=legacy.count("1") - expected.count("1"),
                )
            )
    dump(out / "mask-run" / "audit.json", check(out / "mask-run"))
    save(out / "six-masks.csv", rows)
    return dict(
        cases=len(rows),
        legacy_on=sum(x["legacy"].count("1") for x in rows),
        independent_on=sum(x["mask"].count("1") for x in rows),
        legacy_extra=sum(x["extra"] for x in rows),
    )


def verify_crossing(out):
    """Two synthetic tracks, a noisy boundary, a missed occupant and three off times."""
    room = load_layout()
    rows = []
    results = []
    for margin in (0.0, 0.15):
        label = "nearest" if margin == 0 else "hysteresis"
        target = out / ("walk-" + label)
        previous = None
        switches = missed = wrong_off = 0
        with Run(
            room,
            settings(room, "delay", 60),
            margin=margin,
            directory=target,
            meta=dict(source="synthetic-walk", target="simulator"),
        ) as run:
            for t in range(74):
                # A walks from left front to right front at t=6, then leaves at t=12.
                # B sits at left rear until t=10. Three detections of B are missing.
                ids, image = [], []
                truth = ["0"] * 6
                if t < 12:
                    truth[int(t >= 6)] = "1"
                    x = (4.03 if t % 2 else 3.95) if t < 6 else 4.35
                    ids.append(11)
                    image.append([x / 8, 1 - 1.5 / 9])
                if t < 10:
                    truth[4] = "1"
                    if not 2 <= t < 5:
                        ids.append(22)
                        image.append([0.25, 1 - 7.5 / 9])
                event = run.tick(t, image, ids=ids, image=True)
                validate(event["ack"], f"{label} at {t}")
                if t < 12:
                    z = event["points"][0][2]
                    switches += int(previous is not None and previous != z)
                    previous = z
                    missed += int(z != 1 + int(t >= 6))
                mask = event["mask"]
                wrong_off += sum(a == "1" and b == "0" for a, b in zip(truth, mask))
                if margin:
                    expected = [t < 66, 6 <= t < 72, False, False, t < 70, False]
                    validate(mask == "".join(str(int(v)) for v in expected), f"deadlines at {t}")
                rows.append(
                    dict(
                        strategy=label,
                        t=t,
                        truth="".join(truth),
                        counts="".join(map(str, event["counts"])),
                        readback=mask,
                    )
                )
        dump(target / "audit.json", check(target))
        results.append(
            dict(
                strategy=label,
                track_switches=switches,
                wrong_zone_samples=missed,
                occupied_off_samples=wrong_off,
            )
        )
    save(out / "crossing.csv", rows)
    validate([d["track_switches"] for d in results] == [5, 1], "crossing stability")
    return results


def verify_geometry(out):
    # An independent pinhole projection: normalized far width is half the near width.
    base = load_layout()
    calibrated = plan({**base.config, "quad": [[0, 0.9], [1, 0.9], [0.75, 0.1], [0.25, 0.1]]})
    rows = []
    for width, height in ((640, 480), (1280, 720), (1920, 1080)):
        for name, layout in (("full_frame", base), ("calibrated", calibrated)):
            cam = Camera(layout)
            correct = 0
            total = 0
            for i, j in product(range(24), range(36)):
                u, v = (i + 0.5) / 24, (j + 0.5) / 36
                x = width * (u + 0.5 * v) / (1 + v)
                y = height * (0.9 - 0.7 * v) / (1 + v)
                predicted = cam.box_zone((x - 4, y - 8, x + 4, y + 8), width, height)
                truth = 1 + i // 12 + 2 * (j // 12)
                correct += int(predicted == truth)
                total += 1
            if name == "calibrated":
                validate(correct == total, "calibrated grid")
            rows.append(dict(width=width, height=height, method=name, correct=correct, total=total))
    save(out / "projection.csv", rows)
    return rows


def random_plans():
    rng = random.Random(140)
    sizes = set()
    worst = 0
    for i in range(96):
        w, h = rng.randint(3, 19), rng.randint(3, 22)
        n = rng.randint(1, 24)
        config = dict(
            width_m=w,
            depth_m=h,
            seat_rows=rng.randint(1, 16),
            lamp_count=n,
            channels=rng.randint(1, n),
            target_m2=rng.choice((6, 9, 12, 18)),
        )
        if i % 2:
            config["lamps"] = [[rng.uniform(0, w), rng.uniform(0, h)] for _ in range(n)]
        a = plan(config)
        b = plan(config)
        validate(a == b and 1 <= a.n <= a.channels <= n, "determinism and wiring")
        validate(
            all(a.locate(*p) == a.zones[idx] for idx, p in enumerate(a.points)), "site ownership"
        )
        for k in range(100):
            p = (rng.random() * w, rng.random() * h)
            z = a.locate(*p)
            validate(1 <= z <= a.n, "room coverage")
        worst = max(worst, abs(sum(a.sizes) - w * h))
        sizes.add(a.n)
    return dict(layouts=96, points=9600, max_area_error_m2=worst, zone_counts=sorted(sizes))


def verify_connected(out):
    """Pair each regular/irregular plan with its connected counterpart."""
    rng = random.Random(141)
    rows = []
    for n in range(1, 65):
        for variant in range(4):
            width, depth = rng.randint(4, 20), rng.randint(5, 24)
            cfg = dict(
                width_m=width,
                depth_m=depth,
                seat_rows=rng.randint(1, 24),
                lamp_count=n,
                channels=n if variant % 2 == 0 else rng.randint(1, n),
                max_zones=rng.randint(1, n),
            )
            if variant >= 2:
                # Distinct points on a 100 x 100 lattice, no near-duplicate rejection.
                cfg["lamps"] = [
                    [(p % 100 + 0.5) * width / 100, (p // 100 + 0.5) * depth / 100]
                    for p in rng.sample(range(10000), n)
                ]
            original = plan(cfg)
            paired = plan(dict(cfg, mode="connected"))
            before, after = (r.describe()["topology"] for r in (original, paired))
            validate(
                original.n == paired.n and original.channels == paired.channels, "changed capacity"
            )
            validate(max(after["zone_parts"] + after["circuit_parts"]) == 1, "disconnected merge")
            validate(
                all(paired.locate(*p) == z for p, z in zip(paired.points, paired.zones)),
                "site mismatch",
            )
            validate(math.isclose(sum(paired.sizes), width * depth, rel_tol=1e-8), "coverage")
            rows.append(
                dict(
                    lamps=n,
                    variant=variant,
                    width=width,
                    depth=depth,
                    channels=paired.channels,
                    zones=paired.n,
                    auto_max_parts=max(before["zone_parts"]),
                    connected_max_parts=max(after["zone_parts"]),
                    auto_max_circuit_parts=max(before["circuit_parts"]),
                    connected_max_circuit_parts=max(after["circuit_parts"]),
                )
            )
    save(out / "connectivity.csv", rows)
    return dict(
        layouts=len(rows),
        auto_split=sum(r["auto_max_parts"] > 1 for r in rows),
        connected_split=sum(r["connected_max_parts"] > 1 for r in rows),
        auto_split_circuit=sum(r["auto_max_circuit_parts"] > 1 for r in rows),
        connected_split_circuit=sum(r["connected_max_circuit_parts"] > 1 for r in rows),
    )


def verify_shared_row(out):
    """Targeted stress case: one long middle circuit separates two side seats."""
    rows = []
    for w, d in product((4, 6, 8, 10), (3, 6, 9)):
        cfg = dict(
            name=f"中排共线 · {w} × {d} 米",
            width_m=w,
            depth_m=d,
            seat_rows=6,
            lamps=[
                [w * 0.1, d / 6, 1],
                [w * 0.1, d / 2, 2],
                [w * 0.9, d / 2, 2],
                [w * 0.1, d * 5 / 6, 3],
            ],
            max_zones=2,
            target_m2=4,
        )
        if (w, d) == (8, 6):
            dump(out / "shared-row.json", cfg)
        pair = dict(width_m=w, depth_m=d)
        for mode in ("auto", "connected"):
            r = plan(dict(cfg, mode=mode))
            report = r.describe()["topology"]
            validate(
                r.pins == (1, 2, 2, 3) and r.n == 2 and max(report["circuit_parts"]) == 1,
                "wiring or target changed",
            )
            pair[mode + "_zones"] = " ".join(map(str, r.zones))
            pair[mode + "_max_parts"] = max(report["zone_parts"])
        validate(pair["connected_max_parts"] == 1, "separated region")
        rows.append(pair)
    save(out / "shared-row.csv", rows)
    return dict(
        layouts=len(rows),
        auto_split=sum(r["auto_max_parts"] > 1 for r in rows),
        connected_split=sum(r["connected_max_parts"] > 1 for r in rows),
    )


def generate(out):
    out.mkdir(exist_ok=False, parents=True)
    cases = {}
    entries = []
    presets = {f.stem: load_layout(f) for f in sorted(STANDARD.parent.glob("*.json"))}
    for name, room in presets.items():
        events = []
        with Run(room, settings(room, "immediate")) as r:
            for j, point in enumerate(room.points):
                e = r.tick(j * 0.25, [point])
                expected = "".join("1" if z == room.zones[j] else "0" for z in room.mapping)
                validate(
                    e["ack"] and sum(e["counts"]) == 1 and e["mask"] == expected,
                    "single-lamp response",
                )
                events.append(
                    {
                        k: e[k]
                        for k in (
                            "mask",
                            "counts",
                            "manual",
                            "states",
                            "remaining",
                            "points",
                            "outside",
                            "valid",
                            "ack",
                        )
                    }
                )
        cases[name] = dict(room=room.describe(), events=events)
        dump(out / (name + "-plan.json"), room.describe())
        entries.append(
            dict(
                example=name,
                width=room.width,
                depth=room.depth,
                lamps=len(room.points),
                circuits=room.channels,
                zones=room.n,
                checks=len(events),
                area_m2=round(sum(room.sizes), 8),
                fits_six=room.channels <= 6,
            )
        )
    save(out / "layouts.csv", entries)
    result = dict(
        six=verify_six(out),
        crossing=verify_crossing(out),
        projection=verify_geometry(out),
        random=random_plans(),
        connectivity=verify_connected(out),
        shared_row=verify_shared_row(out),
        layouts=entries,
    )
    dump(out / "summary.json", result)
    (out / "分区与回路验证.html").write_bytes(page_bytes(cases))
    print(result["six"], result["random"])
    print(result["projection"][:2])
    print(result["crossing"])
    print("Preset checks", sum(x["checks"] for x in entries))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=RESULTS / "validation")
    generate(p.parse_args().out)
