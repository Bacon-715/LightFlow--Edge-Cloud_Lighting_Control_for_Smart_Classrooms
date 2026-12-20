"""Compare strategies on a single video pass. Without annotations only report observable output."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import math
from control import Lighting, DARK, valid_counts
from .compare import POLICIES, evaluate, save_csv

ZONES = ("front", "middle", "back")


def load_run(folder):
    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8-sig"))
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8-sig"))
    if (
        cfg.get("source_type") == "camera"
        or summary["reason"] != "eof"
        or summary["loops_completed"]
    ):
        raise ValueError("需要从开头播放至结尾的一轮文件输入")
    fps = cfg["source_fps"]
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("源帧率无效")
    with (folder / "frames.csv").open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or len(rows) != summary["rows"] or summary["errors"]:
        raise ValueError("记录不完整或存在运行错误，请先审计")
    signals = []
    for i, r in enumerate(rows, 1):
        if (
            int(r["frame_id"]) != i
            or r["cycle"] != "0"
            or r["detection_valid"] != "1"
            or r["error_type"]
        ):
            raise ValueError(f"记录 {i} 不适用于单轮对照")
        counts = tuple(int(r[z + "_count"]) for z in ZONES)
        frame = int(r["source_frame"])
        if not valid_counts(counts) or frame < 1 or (signals and frame <= signals[-1][0]):
            raise ValueError(f"记录 {i} 的人数或帧编号有误")
        signals.append((frame, (frame - 1) / fps, counts))
    return signals, cfg


def load_truth(path, signals):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len(signals):
        raise ValueError("标注数量与视频采样数量不同")
    truth = []
    for row, (frame, at, _) in zip(rows, signals):
        if int(row["source_frame"]) != frame or not math.isclose(
            float(row["time_s"]), at, abs_tol=1e-5, rel_tol=0
        ):
            raise ValueError("标注未对齐源帧")
        values = tuple(row[z] for z in ZONES)
        if any(v not in ("0", "1") for v in values):
            raise ValueError(f"源帧 {frame} 有未知区域，保留为待复核，不能计算整段误关")
        truth.append(tuple(map(int, values)))
    return truth


def replay(folder, output, labels=None):
    signals, cfg = load_run(folder)
    output.mkdir(parents=True, exist_ok=True)
    template = output / "occupancy-template.csv"
    if not template.exists():
        save_csv(
            template,
            [
                dict(source_frame=f, time_s=round(t, 6), front="", middle="", back="")
                for f, t, _ in signals
            ],
        )
    truth = load_truth(labels, signals) if labels else None
    # Close the window at the last observed timestamp. No post-video extrapolation.
    times = [s[1] for s in signals]
    deltas = [b - a for a, b in zip(times, times[1:])] + [0.0]
    if truth and any(dt > 1.5 for dt in deltas):
        raise ValueError("采样间隔超过 1.5 秒，请先核实长间隔内的占用情况")
    digest = hashlib.sha256(json.dumps(signals).encode()).hexdigest()
    results = []
    for name, settings in POLICIES.items():
        common = dict(
            strategy=name,
            samples=len(signals),
            rate=cfg["rate"],
            signals_sha256=digest,
            has_truth=int(bool(truth)),
        )
        previous = DARK
        logic = Lighting(settings)
        switches = holds = 0
        lamp_seconds = 0.0
        for (_, at, counts), dt in zip(signals, deltas):
            d = logic.step(at, counts)
            switches += sum(x != y for x, y in zip(previous, d.mask))
            lamp_seconds += dt * d.mask.count("1")
            holds += d.states.count("pending")
            previous = d.mask
        common.update(
            lamp_switches=switches,
            lamp_seconds=round(lamp_seconds, 3),
            pending_zone_samples=holds,
            final_mask=previous,
        )
        if truth:
            samples = ((t, y, c, dt) for (_, t, c), y, dt in zip(signals, truth, deltas))
            metrics, _ = evaluate(samples, settings)
            common.update({k: round(v, 6) for k, v in metrics.items()})
        results.append(common)
    save_csv(output / ("labelled.csv" if truth else "observed.csv"), results)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="在同一组已审计的视频检测结果上比较策略")
    p.add_argument("folder", type=Path)
    p.add_argument("--labels", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    results = replay(a.folder, a.out or a.folder / "strategies", a.labels)
    for r in results:
        if r["strategy"] in ("immediate", "delay-60"):
            print(
                r["strategy"],
                r["samples"],
                r["lamp_switches"],
                r["lamp_seconds"],
                "labels",
                r["has_truth"],
            )
