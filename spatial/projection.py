"""Project normalized camera coordinates and map person boxes onto floor cells."""

import math
from .layout import dist2


def square_to_quad(q):
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = q
    a, b, c = x1 - x2, x3 - x2, x0 - x1 + x2 - x3
    d, e, f = y1 - y2, y3 - y2, y0 - y1 + y2 - y3
    den = a * e - b * d
    g, h = (c * e - b * f) / den, (a * f - c * d) / den
    return (
        x1 - x0 + g * x1,
        x3 - x0 + h * x3,
        x0,
        y1 - y0 + g * y1,
        y3 - y0 + h * y3,
        y0,
        g,
        h,
        1.0,
    )


def inverse(m):
    a, b, c, d, e, f, g, h, i = m
    # An inverse up to a common scale is sufficient for homogeneous coordinates.
    return (
        e * i - h * f,
        c * h - b * i,
        b * f - c * e,
        f * g - d * i,
        a * i - c * g,
        c * d - a * f,
        d * h - e * g,
        b * g - a * h,
        a * e - b * d,
    )


def project(m, x, y):
    a, b, c, d, e, f, g, h, i = m
    w = g * x + h * y + i
    if abs(w) < 1e-12:
        return None
    return (a * x + b * y + c) / w, (d * x + e * y + f) / w


class Camera:
    def __init__(self, room):
        self.room = room
        self.forward = square_to_quad(room.quad)
        self.reverse = inverse(self.forward)

    def image(self, x, y):
        return project(self.forward, x / self.room.width, y / self.room.depth)

    def floor(self, u, v):
        if not all(map(math.isfinite, (u, v))):
            raise ValueError("非有限坐标")
        p = project(self.reverse, u, v)
        if p is None or min(p) < -1e-8 or max(p) > 1 + 1e-8:
            return None
        return tuple(
            max(0.0, min(1.0, c)) * span for c, span in zip(p, (self.room.width, self.room.depth))
        )

    def anchor(self, b, width, height):
        if (
            width <= 0
            or height <= 0
            or len(b) < 4
            or not all(map(math.isfinite, b[:4]))
            or b[2] <= b[0]
            or b[3] <= b[1]
        ):
            raise ValueError("检测框或图像尺寸无效")
        u = (b[0] + b[2]) / (2 * width)
        v = (b[1] + b[3]) / (2 * height) if self.room.anchor == "center" else b[3] / height
        return u, v

    def box_zone(self, b, width, height):
        p = self.floor(*self.anchor(b, width, height))
        return self.room.locate(*p) if p is not None else None


class Sensor:
    """Every accepted person contributes to at most one zone, never to a whole row."""

    def __init__(self, room, margin=0.0):
        if not 0 <= margin <= 2:
            raise ValueError("边界滞回距离应为 0～2 米")
        self.room = room
        self.cam = Camera(room)
        self.margin = margin
        self.previous = {}

    def reset(self):
        self.previous = {}

    def assign(self, positions, *, image=False, ids=None):
        if len(positions) > 100:
            raise ValueError("单帧最多 100 人")
        ids = [None] * len(positions) if ids is None else ids
        active = [n for n in ids if n is not None]
        if len(set(active)) != len(active) or len(ids) != len(positions):
            raise ValueError("同帧轨迹编号重复或与人数不匹配")
        counts = [0] * self.room.n
        retained = {}
        located = []
        skipped = 0
        for raw, tid in zip(positions, ids):
            if len(raw) != 2 or not all(map(math.isfinite, raw)):
                raise ValueError("需要两个有限的定位坐标")
            p = self.cam.floor(*raw) if image else raw
            z = self.room.locate(*p) if p is not None else None
            if z is None:
                skipped += 1
                continue
            old = self.previous.get(tid)
            if self.margin and old is not None and old != z:
                best = math.sqrt(min(dist2(p, a) for a in self.room.points))
                prior = math.sqrt(
                    min(dist2(p, a) for a, k in zip(self.room.points, self.room.zones) if k == old)
                )
                if prior - best <= self.margin + 1e-9:
                    z = old
            if tid is not None:
                retained[tid] = z
            counts[z - 1] += 1
            located.append([p[0], p[1], z, tid])
        self.previous = retained
        return tuple(counts), located, skipped
