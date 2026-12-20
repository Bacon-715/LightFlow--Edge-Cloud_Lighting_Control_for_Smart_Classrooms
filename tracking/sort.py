"""SORT-style baseline, a local implementation of the motion model in arXiv:1602.00763.
All tracks are stream-local and never carry appearance descriptors.
"""

import numpy as np
from scipy.optimize import linear_sum_assignment


def overlaps(left, right):
    a = np.asarray(left, dtype=float).reshape(-1, 4)
    b = np.asarray(right, dtype=float).reshape(-1, 4)
    start = np.maximum(a[:, None, :2], b[None, :, :2])
    end = np.minimum(a[:, None, 2:], b[None, :, 2:])
    intersection = np.prod(np.maximum(0.0, end - start), axis=-1)
    area = lambda x: np.prod(np.maximum(x[:, 2:] - x[:, :2], 0.0), axis=-1)
    return intersection / np.maximum(area(a)[:, None] + area(b)[None, :] - intersection, 1e-12)


def matches(left, right, threshold):
    """Maximize number of eligible pairs, breaking ties by total IoU."""
    iou = overlaps(left, right)
    benefit = np.where(iou >= threshold, 1 + min(iou.shape) + iou, 0.0)
    rows, cols = linear_sum_assignment(-benefit)
    return [(int(i), int(j)) for i, j in zip(rows, cols) if iou[i, j] >= threshold]


def observation(rect):
    x, y, r, b = rect
    w, h = r - x, b - y
    return np.array([(x + r) / 2, (y + b) / 2, w * h, w / h])


# Unit step is one processed sample. Position, area, ratio, then three velocities.
F = np.eye(7)
F[:3, 4:] = np.eye(3)
Q = np.diag([1.0, 1.0, 1.0, 1.0, 0.01, 0.01, 0.0001])
R = np.diag([1.0, 1.0, 10.0, 10.0])


class _Filter:
    def __init__(self, rect, number):
        self.x = np.r_[observation(rect), np.zeros(3)]
        self.p = np.diag([10.0, 10.0, 10.0, 10.0, 1e4, 1e4, 1e4])
        self.id = number
        self.missed = 0
        self.hits = 1

    def box(self):
        x, y, s, r = self.x[:4]
        w = np.sqrt(max(s, 1e-8) * max(r, 1e-8))
        h = max(s, 1e-8) / w
        return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)

    def predict(self):
        if self.x[2] + self.x[6] <= 0:
            self.x[6] = 0
        self.x = F @ self.x
        self.p = F @ self.p @ F.T + Q
        self.missed += 1

    def observe(self, rect):
        gain = np.linalg.solve(self.p[:4, :4] + R, self.p[:, :4].T).T
        self.x += gain @ (observation(rect) - self.x[:4])
        adjust = np.eye(7)
        adjust[:, :4] -= gain
        self.p = adjust @ self.p @ adjust.T + gain @ R @ gain.T
        self.hits = self.hits + 1 if self.missed == 1 else 1
        self.missed = 0


class Sort:
    """IoU 0.3, two consecutive observations to confirm, no extrapolated output."""

    def __init__(self, age):
        self.age = age
        self.filters = []
        self.sequence = 0
        self.frame = 0

    def update(self, coords):
        self.frame += 1
        for kf in self.filters:
            kf.predict()
        pairs = matches([kf.box() for kf in self.filters], coords, 0.30)
        assigned = set()
        result = []
        for i, j in pairs:
            kf = self.filters[i]
            kf.observe(coords[j])
            assigned.add(j)
            if kf.hits >= 2 or self.frame == 1:
                result.append((kf.id, kf.box(), j))
        for j, b in enumerate(coords):
            if j not in assigned:
                self.sequence += 1
                kf = _Filter(b, self.sequence)
                self.filters.append(kf)
                if self.frame == 1:
                    result.append((kf.id, kf.box(), j))
        self.filters = [t for t in self.filters if t.missed <= self.age]
        return result
