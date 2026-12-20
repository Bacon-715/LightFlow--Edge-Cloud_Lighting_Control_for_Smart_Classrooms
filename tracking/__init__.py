"""Tracking adapters. Strong observations always survive the lighting path."""

from dataclasses import dataclass
import math
import os
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from control import valid_counts
from vision import Detection, zone_index

TRACKERS = ("none", "sort", "bytetrack", "botsort")
DEFAULT_WEAK_LIMIT = 30.0


@dataclass(frozen=True)
class Track:
    id: int | None
    rect: tuple
    index: int

    def zone(self, height):
        return zone_index((self.rect[1] + self.rect[3]) / 2, height)


def make_ultra(kind, hz, high, low):
    os.environ.setdefault("YOLO_AUTOINSTALL", "False")
    try:
        import lap
        from ultralytics.trackers import BYTETracker, BOTSORT
    except ImportError as e:
        raise RuntimeError("跟踪依赖未就绪，请安装 pc/requirements-tracking.txt") from e
    options = SimpleNamespace(
        track_high_thresh=high,
        track_low_thresh=low,
        new_track_thresh=high,
        track_buffer=30,
        match_thresh=0.8,
        fuse_score=False,
        with_reid=False,
        gmc_method="none",
        proximity_thresh=0.5,
        appearance_thresh=0.8,
    )
    cls = BYTETracker if kind == "bytetrack" else BOTSORT
    return cls(args=options, frame_rate=max(1, round(hz)))


class Tracker:
    """One instance per sequential stream. Inputs are (x1,y1,x2,y2,score) without class IDs."""

    def __init__(self, kind, hz, high=0.20, low=0.10, max_gap=1.5, weak_limit=DEFAULT_WEAK_LIMIT):
        if (
            kind not in TRACKERS
            or not 0 <= low < high <= 1
            or not math.isfinite(hz)
            or hz <= 0
            or not math.isfinite(max_gap)
            or max_gap <= 0
        ):
            raise ValueError("跟踪器、阈值或采样率无效")
        if weak_limit is not None and (not math.isfinite(weak_limit) or not 0 <= weak_limit <= 120):
            raise ValueError("低分续接上限应为 0～120 秒")
        self.weak_limit = weak_limit
        self.kind, self.hz, self.high, self.low, self.max_gap = kind, hz, high, low, max_gap
        self.restart()

    def restart(self):
        self.last = None
        self.previous = {}
        if self.kind == "sort":
            from .sort import Sort

            self.engine = Sort(max(1, round(self.hz)))
        elif self.kind != "none":
            self.engine = make_ultra(self.kind, self.hz, self.high, self.low)

    def step(self, at, boxes, height, *, locate=None):
        if not math.isfinite(at) or at < 0 or self.last is not None and at <= self.last:
            raise ValueError("跟踪需要严格递增的时间戳")
        if height <= 0 or not math.isfinite(height):
            raise ValueError("图像高度无效")
        if self.last is not None and at - self.last > self.max_gap + 1e-9:
            self.restart()
        if any(
            len(b) != 5
            or not all(map(math.isfinite, b))
            or b[0] >= b[2]
            or b[1] >= b[3]
            or not 0 <= b[4] <= 1
            for b in boxes
        ):
            raise ValueError("跟踪候选框无效")
        self.last = at
        strong = [j for j, b in enumerate(boxes) if b[4] >= self.high]
        if self.kind == "none":
            tracks = [Track(None, tuple(boxes[j][:4]), j) for j in strong]
        elif self.kind == "sort":
            tracks = [
                Track(n, tuple(float(v) for v in rect), strong[j])
                for n, rect, j in self.engine.update([boxes[i][:4] for i in strong])
            ]
        else:
            data = np.asarray(boxes, dtype=np.float32).reshape(-1, 5)
            wh = data[:, 2:4] - data[:, :2]
            samples = SimpleNamespace(
                xywh=np.hstack((data[:, :2] + wh / 2, wh)),
                conf=data[:, 4],
                cls=np.zeros(len(data), np.float32),
            )
            # Even empty frames advance the motion model and expire old tracks.
            results = self.engine.update(samples)
            tracks = [
                Track(int(row[4]), tuple(float(x) for x in row[:4]), int(row[7])) for row in results
            ]
        if len({t.index for t in tracks}) != len(tracks) or any(
            not 0 <= t.index < len(boxes)
            or not all(map(math.isfinite, t.rect))
            or t.rect[2] <= t.rect[0]
            or t.rect[3] <= t.rect[1]
            for t in tracks
        ):
            raise ValueError("跟踪器返回无效关联")
        # For control, never lose a strong first detection. Only promote a weak
        # observation if an active track was supported in this zone last frame.
        keep = set(strong)
        supported = {}
        for t in tracks:
            b = boxes[t.index]
            z = locate(b) if locate else zone_index((b[1] + b[3]) / 2, height)
            if z is None:
                continue
            if t.id is None:
                continue
            if t.index in keep:
                supported[t.id] = (z, None)
                continue
            prev_zone, first_weak = self.previous.get(t.id, (None, None))
            if (
                prev_zone == z
                and (locate(t.rect) if locate else t.zone(height)) == z
                and b[4] > self.low
            ):
                since = at if first_weak is None else first_weak
                if self.weak_limit is None or at - since < self.weak_limit - 1e-9:
                    keep.add(t.index)
                    supported[t.id] = (z, since)
        self.previous = supported
        return tracks, sorted(keep)


def counts_for(indices, boxes, height):
    counts = [0, 0, 0]
    for j in indices:
        b = boxes[j]
        counts[zone_index((b[1] + b[3]) / 2, height)] += 1
    return tuple(counts)


class TrackedDetector:
    """Keep a separate, auditable trail of raw candidates and accepted observations."""

    def __init__(self, detector, tracker):
        self.detector = detector
        self.tracker = tracker
        self.shape = None
        self.record = None
        self.fresh = True

    def reset(self):
        self.tracker.restart()
        self.record = None
        self.fresh = True

    def predict_at(self, frame, at):
        raw = self.detector.predict(frame)
        started = perf_counter()
        if self.shape is not None and self.shape != frame.shape:
            self.reset()
        self.shape = frame.shape
        height = frame.shape[0]
        candidates = [[*b.xyxy, b.confidence] for b in raw.boxes]
        if not valid_counts(raw.counts) or counts_for(
            range(len(candidates)), candidates, height
        ) != tuple(raw.counts):
            raise ValueError("候选框与检测人数不一致，禁止按无人处理")
        tracks, indices = self.tracker.step(at, candidates, height)
        accepted = tuple(raw.boxes[j] for j in indices)
        self.record = dict(
            reset=self.fresh,
            method=self.tracker.kind,
            height=height,
            at=at,
            candidates=candidates,
            tracks=[[t.id, t.index, *t.rect] for t in tracks],
            keep=indices,
            ms=round((perf_counter() - started) * 1000, 4),
        )
        self.fresh = False
        return Detection(
            counts_for(indices, candidates, height), accepted, raw.inference_ms, raw.device
        )
