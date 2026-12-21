"""Compare box anchors with identical detections. No camera, images or boxes in output."""

import argparse
from collections import Counter
import csv
from dataclasses import replace
import hashlib
from pathlib import Path

from spatial.layout import ROOT, RESULTS, STANDARD, load_layout, validate_quad
from spatial.projection import Camera
from spatial.runtime import dump
from .spatial_validation import save


def compare(room, boxes, width, height, shift=0.01):
    if not 0 < shift <= 0.05:
        raise ValueError("角点扰动比例须在 0 到 0.05 之间且大于零")
    cams = [Camera(replace(room, anchor=a)) for a in ("center", "bottom")]
    perturbed = []
    for i, xy in enumerate(room.quad):
        q = list(room.quad)
        q[i] = tuple(v + max(-shift, min(shift, 0.5 - v)) for v in xy)
        perturbed.append(Camera(replace(room, anchor="center", quad=validate_quad(q))))
    changes = 0
    inside_diff = 0
    boundary = 0
    counts = [Counter(), Counter()]
    for box in boxes:
        a, b = (cam.box_zone(box, width, height) for cam in cams)
        counts[0][a] += 1
        counts[1][b] += 1
        if a != b:
            if a is None or b is None:
                boundary += 1
            else:
                inside_diff += 1
        if any(cam.box_zone(box, width, height) != a for cam in perturbed):
            changes += 1
    row = dict(
        boxes=len(boxes),
        inside_switch=inside_diff,
        inside_outside_switch=boundary,
        any_anchor_switch=inside_diff + boundary,
        corner_sensitive=changes,
        center_outside=counts[0][None],
        bottom_outside=counts[1][None],
    )
    for name, c in zip(("center", "bottom"), counts):
        for i in range(1, room.n + 1):
            row[f"{name}_{i}"] = c[i]
    return row


def run(args):
    from vision import Detector
    from vision.detector import decode_image

    room = load_layout(args.layout)
    if args.images:
        paths = sorted(
            p
            for p in args.images.iterdir()
            if p.is_file() and p.suffix.lower() in (".jpg", ".png", ".jpeg", ".bmp")
        )
    else:
        with (ROOT / "tests" / "sample_labels.csv").open(encoding="utf-8-sig") as f:
            paths = [ROOT / "data" / x["path"] for x in csv.DictReader(f)]
    if not paths or any(not p.is_file() for p in paths):
        raise ValueError("请提供本地样图目录 --images 或恢复项目私有样图")
    if args.out.exists():
        raise FileExistsError(args.out)
    detector = Detector(device=args.device, conf=0.20)
    rows = []
    for i, path in enumerate(paths, 1):
        frame = decode_image(path.read_bytes())
        h, w = frame.shape[:2]
        boxes = [box.xyxy for box in detector.predict(frame).boxes]
        rows.append(dict(sample=i, **compare(room, boxes, w, h, args.shift)))
    summary = dict(
        samples=len(rows),
        layout_hash=room.fingerprint,
        device=detector.device,
        model_sha256=hashlib.sha256(detector.weights.read_bytes()).hexdigest(),
        shift=args.shift,
        conf=0.20,
        **{k: sum(r[k] for r in rows) for k in rows[0] if k != "sample"},
    )
    args.out.mkdir(exist_ok=False, parents=True)
    save(args.out / "anchors.csv", rows)
    dump(args.out / "summary.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="比较中心点、底边中点及四角扰动，只保存计数")
    p.add_argument("--images", type=Path)
    p.add_argument("--layout", type=Path, default=STANDARD.parent / "sample-camera.json")
    p.add_argument("--device", default="cpu", choices=("cpu", "cuda:0", "auto"))
    p.add_argument("--shift", type=float, default=0.01)
    p.add_argument("--out", type=Path, default=RESULTS / "anchors")
    run(p.parse_args())
