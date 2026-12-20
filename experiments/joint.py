"""Controlled tests with boxes, not photographs. Test full misses and weak evidence separately."""

import argparse
import math
import json
from pathlib import Path

from .association import Sample, METHODS, OUT, run_method, digest
from .compare import evaluate, save_csv
from .delay_study import CONFIGS, summarize

CASES = {
    "低分静坐": "前区在第 35 到 110 秒连续给出低分框，实际始终有人。",
    "完全遮挡": "前区在第 35 到 110 秒没有任何候选框，实际始终有人。",
    "重复遮挡": "前区先完全漏检 15 秒，恢复 5 秒后再完全漏检 98 秒。",
    "短时入场": "第 5 秒起后区只停留半秒，随后仍有其他人进出。",
    "跨区移动": "同一人从后区缓慢经过中区到前区，另有一人向后移动。",
    "离场残影": "人已离开，原位置连续 25 秒仍有低分框，考察额外亮灯。",
    "孤立误报": "教室空置，仅在 10 秒出现一次高分误报和两次孤立低分框。",
}
HEIGHT = 1000


def scene(name, hz=4):
    if name not in CASES:
        raise ValueError(name)
    for i in range(380 * hz):
        t = i / hz
        boxes, gt = [], []

        def person(n, x, y, score=0.85, real=True):
            # Geometry stays in pixel space. Detections have deterministic small localization noise.
            rect = (x - 38, y - 65, x + 38, y + 65)
            if real:
                gt.append((*rect, n))
            if score is None:
                return
            dx = 2 * math.sin(1.5 * t + n)
            dy = 2 * math.cos(t + n)
            boxes.append((rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy, score))

        if name == "跨区移动":
            if 5 <= t < 85:
                y = 115 + (t - 5) * 6
                person(1, 300, y)
                person(2, 550, 710 - y)
        elif name == "孤立误报":
            if t in (2, 10, 50):
                person(1, 420, 650, 0.9 if t == 10 else 0.15, False)
        else:
            if name == "短时入场" and 5 <= t < 5.5:
                person(3, 400, 120)
            if 10 <= t < 155:
                score = 0.87
                if name == "低分静坐" and 35 <= t < 110:
                    score = 0.15
                if name == "完全遮挡" and 35 <= t < 110:
                    score = None
                if name == "重复遮挡" and (20 <= t < 35 or 40 <= t < 138):
                    score = None
                person(1, 300, 600, score)
            if name == "离场残影" and 155 <= t < 180:
                person(1, 300, 600, 0.15, False)
            if 20 <= t < 50:
                person(2, 640, 300)
        yield Sample(t, tuple(boxes), tuple(gt))


def budget(out):
    # Replay exactly the same weak-box prefix as if a seated person remained,
    # or as if a background response persisted after departure.
    rows = []
    hz = 4
    prefix = [
        Sample(i / hz, ((310.0, 500.0, 390.0, 620.0, 0.85 if i / hz < 10 else 0.15),))
        for i in range(130 * hz)
    ]
    for limit in (0, 5, 15, 30, None):
        guarded = [item[2] for item in run_method(prefix, HEIGHT, hz, "bytetrack", limit)]
        for length in (5, 15, 30, 45, 60, 75, 90, 105, 120):
            for stayed in (False, True):
                seq = []
                for i in range(300 * hz):
                    t = i / hz
                    present = (1, 0, 0) if t < 10 or stayed and t < 20 + length else (0, 0, 0)
                    obs = guarded[i] if t < 10 + length else present
                    seq.append((t, present, obs, 1 / hz))
                for key in ("fixed60", "v2-60"):
                    metrics, _ = evaluate(seq, CONFIGS[key])
                    rows.append(
                        dict(
                            limit_s=limit if limit is not None else "unlimited",
                            duration=length,
                            truth="present" if stayed else "absent",
                            policy=key,
                            **metrics,
                        )
                    )
    save_csv(out / "weak-per-case.csv", rows)
    save_csv(out / "weak-summary.csv", summarize(rows, ("limit_s", "truth", "policy")))


def joint(out):
    from vision import zone_index

    out.mkdir(parents=True, exist_ok=True)
    budget(out)
    rows = []
    timelines = {}
    for name in CASES:
        seq = list(scene(name))
        signature = digest(seq)
        truth = [
            tuple(
                int(any(zone_index((b[1] + b[3]) / 2, HEIGHT) == j for b in s.truth))
                for j in range(3)
            )
            for s in seq
        ]
        timelines[name] = {}
        for method in METHODS:
            results = list(run_method(seq, HEIGHT, 4, method))
            for mode, column in (("tracker", 1), ("lighting", 2)):
                samples = [(s.t, y, res[column], 0.25) for s, y, res in zip(seq, truth, results)]
                for policy, settings in CONFIGS.items():
                    metrics, segments = evaluate(samples, settings, trace=True)
                    rows.append(
                        dict(
                            case=name,
                            method=method,
                            mode=mode,
                            policy=policy,
                            inputs_sha256=signature,
                            **metrics,
                        )
                    )
                    timelines[name][f"{method}/{mode}/{policy}"] = segments
        print(name, flush=True)
    save_csv(out / "joint-per-case.csv", rows)
    save_csv(out / "joint-summary.csv", summarize(rows, ("method", "mode", "policy")))
    (out / "timelines.json").write_text(
        json.dumps(
            dict(cases=CASES, timelines=timelines), ensure_ascii=False, separators=(",", ":")
        ),
        encoding="utf-8",
    )
    print("Joint trials", len(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT / "joint")
    joint(parser.parse_args().out)
