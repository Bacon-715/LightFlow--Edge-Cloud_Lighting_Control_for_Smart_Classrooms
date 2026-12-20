"""Compare detector counts before resizing, after resizing and after actual MJPEG replay."""

import argparse
import csv
from pathlib import Path
import sys

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_source import STEPS
from vision import Detector, decode_image


def compare(run):
    with (ROOT / "tests/sample_labels.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    detector = Detector()
    cap = cv2.VideoCapture(str(run / "samples.avi"))
    results = []
    try:
        for row in rows:
            source = decode_image((ROOT / "data" / row["path"]).read_bytes())
            resized = cv2.resize(source, (640, 640), interpolation=cv2.INTER_AREA)
            cap.set(cv2.CAP_PROP_POS_FRAMES, STEPS.index(row["id"]) * 16)
            ok, replay = cap.read()
            if not ok:
                raise RuntimeError("无法解码指定的样图视频")
            counts = [detector.predict(frame).counts for frame in (source, resized, replay)]
            results.append(
                [
                    row["id"],
                    row["status"],
                    detector.device,
                    *["/".join(map(str, c)) for c in counts],
                ]
            )
    finally:
        cap.release()
    with (run / "input-comparison.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["样图", "参考状态", "设备", "原尺寸原图", "缩放至640", "MJPEG回放"])
        w.writerows(results)
    for rec in results:
        print(*rec)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("run", type=Path, help="包含 samples.avi 的五图实验目录")
    compare(p.parse_args().run)
