"""Paired, offline association experiment. No downloaded images or identity features."""

import argparse
from collections import Counter, defaultdict
import configparser
import csv
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter
import zipfile
from importlib.metadata import version
import numpy as np
from control import Lighting, Settings, DARK
from tracking import Tracker, counts_for, DEFAULT_WEAK_LIMIT
from tracking.sort import matches
from vision import zone_index
from .compare import RESULTS, save_csv

# A high-only ablation is the exact same tracker without second-pass candidates.
METHODS = ("none", "sort", "byte-high", "bytetrack", "botsort")
HOLDS = {
    "immediate": Settings("immediate"),
    "fixed60": Settings(),
    "legacy60": Settings("adaptive"),
    "v2-60": Settings("adaptive-v2"),
}
ARCHIVE = "0aa79322e91583369f42f17c4d79a0b145380d8732487bba59272048dc82b2b9"
OUT = RESULTS / "v1.3.1"


@dataclass(frozen=True)
class Sample:
    t: float
    boxes: tuple
    truth: tuple | None = None


def digest(samples):
    h = hashlib.sha256()
    for frame in samples:
        h.update(
            json.dumps((frame.t, frame.boxes), separators=(",", ":"), allow_nan=False).encode()
        )
    return h.hexdigest()


def mot_sequences(path):
    # Read named text members only. The archive is never extracted.
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE:
        raise ValueError("标注包 SHA-256 与本次实验版本不符")
    with zipfile.ZipFile(path) as z:
        for number in (2, 4, 5, 9, 10, 11, 13):
            name = f"MOT17-{number:02d}-FRCNN"
            pre = "train/" + name + "/"
            cfg = configparser.ConfigParser()
            cfg.read_string(z.read(pre + "seqinfo.ini").decode())
            fps, length, height = (
                cfg.getint("Sequence", key) for key in ("frameRate", "seqLength", "imHeight")
            )

            def read(kind):
                by_frame = defaultdict(list)
                with z.open(pre + kind + "/" + kind + ".txt") as f:
                    for line in f:
                        row = line.decode("ascii").strip().split(",")
                        if kind == "gt" and (int(row[6]) != 1 or int(row[7]) != 1):
                            continue
                        x, y, w, h = map(float, row[2:6])
                        value = float(row[6]) if kind == "det" else int(row[1])
                        if kind == "det" and value < 0.1:
                            continue
                        by_frame[int(row[0])].append((x, y, x + w, y + h, value))
                return by_frame

            det, gt = read("det"), read("gt")
            frames = [
                Sample((i - 1) / fps, tuple(det[i]), tuple(gt[i])) for i in range(1, length + 1)
            ]
            yield name, fps, height, frames


def resample(frames, hz):
    next_time = 0
    for sample in frames:
        if sample.t + 1e-7 >= next_time:
            yield sample
            next_time = (math.floor(sample.t * hz + 1e-6) + 1) / hz


def competition(folder, height):
    cfg, summary, audit = [
        json.loads((folder / (f + ".json")).read_text(encoding="utf-8-sig"))
        for f in ("config", "summary", "audit")
    ]
    if (
        not audit["passed"]
        or summary["reason"] != "eof"
        or summary["loops_completed"]
        or cfg["conf"] != 0.10
        or cfg["rate"] != 8
        or cfg["target"] != "offline"
        or cfg.get("tracker", "none") != "none"
    ):
        raise ValueError("需要已审计、8 Hz、置信度 0.10 的单轮无跟踪离线记录")
    frames = []
    with (folder / "frames.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (
                r["detection_valid"] != "1"
                or r["error_type"]
                or int(r["frame_id"]) != len(frames) + 1
            ):
                raise ValueError("无效样本不能按零人重放")
            boxes = json.loads(r["boxes"])
            t = (int(r["source_frame"]) - 1) / cfg["source_fps"]
            if (frames and t <= frames[-1].t) or any(
                zone_index((b[1] + b[3]) / 2, height) != b[5] for b in boxes
            ):
                raise ValueError("帧号或图像高度不匹配")
            frames.append(Sample(t, tuple(tuple(b[:5]) for b in boxes)))
    if len(frames) != summary["valid"] or len(frames) != audit["rows"]:
        raise ValueError("帧数不匹配")
    return frames


def run_method(samples, height, hz, method, weak_limit=DEFAULT_WEAK_LIMIT):
    if method not in METHODS:
        raise ValueError("跟踪方法无效")
    engine = Tracker("bytetrack" if method == "byte-high" else method, hz, weak_limit=weak_limit)
    for sample in samples:
        b = sample.boxes
        if method == "byte-high":
            b = tuple(v for v in b if v[4] >= 0.20)
        start = perf_counter()
        tracks, keep = engine.step(sample.t, b, height)
        elapsed = (perf_counter() - start) * 1000
        raw = tuple(sum(track.zone(height) == j for track in tracks) for j in range(3))
        safe = counts_for(keep, b, height)
        yield tracks, raw, safe, sum(b[j][4] < 0.20 for j in keep), elapsed


def evaluate_tracks(samples, results, height):
    """Project diagnostic. Adjacent pairs include missed reference pedestrians."""
    counts = Counter()
    prev = {}
    for sample, (tracks, _, _, _, _) in zip(samples, results, strict=True):
        truth = sample.truth
        pairs = matches([b[:4] for b in truth], [tr.rect for tr in tracks], 0.50)
        counts.update(ref_boxes=len(truth), pred_boxes=len(tracks), matched=len(pairs))
        aligned = {i: tracks[j] for i, j in pairs}
        current = {}
        for idx, b in enumerate(truth):
            ref_id = b[4]
            ref_zone = zone_index((b[1] + b[3]) / 2, height)
            tr = aligned.get(idx)
            predicted = tr.zone(height) if tr else None
            number = tr.id if tr else None
            current[ref_id] = ref_zone, predicted, number
            if ref_id not in prev:
                continue
            counts["adjacent"] += 1
            old_ref, old_pred, old_id = prev[ref_id]
            if predicted is None or old_pred is None:
                continue
            counts["both_found"] += 1
            if number is not None and old_id is not None:
                counts["same_id"] += int(number == old_id)
                counts["changed_id"] += int(number != old_id)
            if old_ref == ref_zone:
                counts["stable_pairs"] += 1
                counts["false_jump"] += int(predicted != old_pred)
        prev = current
    return counts


FIELDS = (
    "ref_boxes",
    "pred_boxes",
    "matched",
    "adjacent",
    "both_found",
    "same_id",
    "changed_id",
    "stable_pairs",
    "false_jump",
)


def scores(counts, method):
    def pct(a, b):
        return round(100 * counts[a] / counts[b], 4) if counts[b] else None

    row = {k: counts[k] for k in FIELDS}
    row.update(
        recall_pct=pct("matched", "ref_boxes"),
        pair_detection_pct=pct("both_found", "adjacent"),
        id_coverage_pct=pct("same_id", "adjacent"),
        switch_pct=pct("changed_id", "both_found"),
        spurious_zone_jump_pct=pct("false_jump", "stable_pairs"),
    )
    if method == "none":
        for k in ("same_id", "changed_id", "id_coverage_pct", "switch_pct"):
            row[k] = None
    return row


def mot_report(path, out):
    totals = defaultdict(Counter)
    timings = defaultdict(list)
    detail = []
    manifest = []
    for name, fps, height, original in mot_sequences(path):
        for sampling in ("native", "4Hz"):
            hz = fps if sampling == "native" else 4
            seq = original if sampling == "native" else list(resample(original, hz))
            signature = digest(seq)
            manifest.append(dict(name=name, sampling=sampling, frames=len(seq), sha256=signature))
            for method in METHODS:
                entries = list(run_method(seq, height, hz, method))
                result = evaluate_tracks(seq, entries, height)
                result["frames"] += len(seq)
                totals[sampling, method].update(result)
                times = [item[-1] for item in entries]
                timings[sampling, method].extend(times)
                detail.append(
                    dict(
                        sequence=name,
                        sampling=sampling,
                        method=method,
                        frames=len(seq),
                        inputs_sha256=signature,
                        **scores(result, method),
                        p95_ms=round(float(np.percentile(times, 95)), 4),
                    )
                )
        print(name, len(original), flush=True)
    aggregate = []
    for (sampling, method), counts in totals.items():
        aggregate.append(
            dict(
                sampling=sampling,
                method=method,
                frames=counts["frames"],
                **scores(counts, method),
                p95_ms=round(float(np.percentile(timings[sampling, method], 95)), 4),
            )
        )
    save_csv(out / "mot-per-sequence.csv", detail)
    save_csv(out / "mot-summary.csv", aggregate)
    return aggregate, manifest


def lamp_stats(seq, observations, settings):
    logic = Lighting(settings)
    prev = DARK
    switches = 0
    seconds = 0.0
    for i, (frame, counts) in enumerate(zip(seq, observations, strict=True)):
        mask = logic.step(frame.t, counts).mask
        switches += sum(a != b for a, b in zip(prev, mask))
        if i + 1 < len(seq):
            seconds += (seq[i + 1].t - frame.t) * mask.count("1")
        prev = mask
    return switches, round(seconds, 3)


def clip_report(folder, height, out):
    frames = competition(folder, height)
    rows = []
    for hz in (2, 4, 8):
        seq = list(resample(frames, hz))
        signature = digest(seq)
        for method in METHODS:
            entries = list(run_method(seq, height, hz, method))
            for mode, ix in (("tracker", 1), ("lighting", 2)):
                obs = [entry[ix] for entry in entries]
                record = dict(
                    hz=hz,
                    method=method,
                    mode=mode,
                    frames=len(seq),
                    inputs_sha256=signature,
                    occupied_frames=sum(any(c) for c in obs),
                    output_boxes=sum(sum(c) for c in obs),
                    low_added=sum(e[3] for e in entries) if ix == 2 else None,
                )
                for name, settings in HOLDS.items():
                    switches, duration = lamp_stats(seq, obs, settings)
                    record[name + "_switches"] = switches
                    record[name + "_lamp_s"] = duration
                rows.append(record)
    save_csv(out / "clip-observations.csv", rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description="固定候选框的跟踪对照实验")
    parser.add_argument(
        "--mot", type=Path, help="MOT17Labels.zip，读取七条训练序列的公开 FRCNN 检测及标注"
    )
    parser.add_argument("--clip", type=Path, help="8 Hz 低阈值离线检测目录")
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--out", type=Path, default=OUT / "tracking")
    a = parser.parse_args()
    if not a.mot and not a.clip:
        parser.error("至少提供 --mot 或 --clip")
    a.out.mkdir(parents=True, exist_ok=True)
    report = {
        "packages": {k: version(k) for k in ("numpy", "ultralytics", "scipy", "lap")},
        "settings": {
            "high": 0.20,
            "low": 0.10,
            "iou": 0.50,
            "gmc": False,
            "reid": False,
            "fuse_score": False,
            "track_buffer_s": 1,
            "weak_limit_s": DEFAULT_WEAK_LIMIT,
        },
    }
    if a.mot:
        report["mot"], report["manifest"] = mot_report(a.mot, a.out)
        report["mot_archive_sha256"] = ARCHIVE
    if a.clip:
        report["clip"] = clip_report(a.clip, a.height, a.out)
    (a.out / "tracks.json").write_text(
        json.dumps(report, indent=2, allow_nan=False), encoding="utf-8"
    )
    print("Saved", a.out)


if __name__ == "__main__":
    main()
