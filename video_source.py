"""Capture helpers. No camera is opened at import time."""

import csv
from pathlib import Path
import math

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
STEPS = ("03", "02", "01", "04", "05", "03")


def make_demo(dest, tail_seconds=0):
    """Silent project stills with an optional empty-room tail, never used as labelled real video."""
    with (ROOT / "tests/sample_labels.csv").open(encoding="utf-8-sig") as f:
        paths = {r["id"]: ROOT / "data" / r["path"] for r in csv.DictReader(f)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"MJPG"), 8, (640, 640))
    if not out.isOpened():
        raise RuntimeError("无法写入 MJPEG 样图序列，请检查 OpenCV 和输出路径。")
    try:
        for sid in STEPS:
            frame = cv2.imdecode(np.frombuffer(paths[sid].read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError(f"无法读取样图 {sid}")
            frame = cv2.resize(frame, (640, 640), interpolation=cv2.INTER_AREA)
            for _ in range(16):
                out.write(frame)
        for _ in range(8 * tail_seconds):
            out.write(frame)
    finally:
        out.release()
    return dest


class Capture:
    def __init__(self, source, *, loop=False, retries=5, factory=None):
        self.source = source
        self.camera = isinstance(source, int)
        self.loop = loop
        self.retries = retries
        self.factory = factory or cv2.VideoCapture
        self.cap = None
        self.index = self.cycle = self.failures = 0
        self.fps = 0.0
        self.length = 0

    def open(self):
        self.close()
        cap = self.factory(self.source if self.camera else str(self.source))
        self.cap = cap
        if not cap.isOpened():
            self.close()
            raise OSError("摄像头不可用" if self.camera else "视频无法打开，请检查路径和编码")
        if self.camera:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        fps = cap.get(cv2.CAP_PROP_FPS)
        self.fps = fps if math.isfinite(fps) and fps > 0 else 25.0
        size = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        self.length = int(size) if math.isfinite(size) and size > 0 else 0

    def close(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def __enter__(self):
        try:
            if not self.camera:
                self.open()
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self, *_):
        self.close()

    def read(self):
        """Return (frame, error), (None, None) at EOF. Error frames carry no counts."""
        if self.camera:
            try:
                if not self.cap:
                    self.open()
                ok, frame = self.cap.read()
                if not ok or frame is None or frame.size == 0:
                    raise OSError("读取摄像头失败")
            except (OSError, cv2.error) as exc:
                self.failures += 1
                self.close()
                return None, str(exc)
            self.failures = 0
        else:
            ok, frame = self.cap.read()
            if not ok or frame is None:
                if self.index == 0 or self.index < self.length - 1:
                    return None, "视频为空或在预期结束前解码失败"
                if not self.loop:
                    return None, None
                self.cycle += 1
                self.index = 0
                if not self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0):
                    self.open()
                ok, frame = self.cap.read()
                if not ok or frame is None:
                    return None, "视频循环读取失败"
        self.index += 1
        return frame, None


def draw(frame, detection, hz):
    """Render only on explicit local preview. The stored logs never contain images."""
    from vision import BASE_HEIGHT, BACK_BOUNDARY, MIDDLE_BOUNDARY

    h, w = frame.shape[:2]
    scale = min(1, 960 / max(w, h))
    img = cv2.resize(frame, (round(w * scale), round(h * scale))) if scale != 1 else frame.copy()
    colors = [(175, 212, 38), (80, 191, 255), (255, 161, 92)]
    for boundary in (BACK_BOUNDARY, MIDDLE_BOUNDARY):
        y = round(img.shape[0] * boundary / BASE_HEIGHT)
        cv2.line(img, (0, y), (img.shape[1] - 1, y), (255, 255, 255), 1)
    for b in detection.boxes:
        x, y, r, s = (round(c * scale) for c in b.xyxy)
        c = colors[b.zone]
        cv2.rectangle(img, (x, y), (r, s), c, 2)
        cv2.circle(img, ((x + r) // 2, (y + s) // 2), 3, c, -1)
        cv2.putText(
            img,
            f"{'FMB'[b.zone]} {b.confidence:.2f}",
            (x, max(12, y - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.43,
            c,
            1,
            cv2.LINE_AA,
        )
    cv2.rectangle(img, (0, 0), (min(385, img.shape[1]), 27), (24, 32, 31), -1)
    cv2.putText(
        img,
        f"{hz:.1f} fps   F/M/B: " + " / ".join(map(str, detection.counts)),
        (7, 19),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (245, 255, 245),
        1,
        cv2.LINE_AA,
    )
    return img
