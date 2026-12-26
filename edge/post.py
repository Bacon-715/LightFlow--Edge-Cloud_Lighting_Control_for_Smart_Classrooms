"""Reference YOLOv8 DFL decoder for split NCHW logits."""

import numpy as np


def decode_dense(heads):
    levels = []
    if len(heads) != 6:
        raise ValueError("expected 6 output tensors")
    for level, stride in enumerate((8, 16, 32)):
        raw, cls = heads[2 * level : 2 * level + 2]
        _, _, h, w = raw.shape
        if (
            raw.shape != (1, 64, h, w)
            or cls.shape != (1, 80, h, w)
            or not all(np.isfinite(x).all() for x in (raw, cls))
        ):
            raise ValueError("invalid outputs")
        d = raw.reshape(4, 16, -1).astype(np.float32)
        p = np.exp(d - d.max(axis=1, keepdims=True))
        l, t, r, b = (p * np.arange(16, dtype=np.float32)[None, :, None]).sum(1) / p.sum(1)
        y, x = np.indices((h, w), dtype=np.float32).reshape(2, -1) + 0.5
        xywh = np.array((x + (r - l) / 2, y + (b - t) / 2, l + r, t + b)) * stride
        scores = 1 / (1 + np.exp(-np.clip(cls.reshape(80, -1).astype(np.float32), -80, 80)))
        levels.append(np.vstack((xywh, scores)))
    return np.hstack(levels)


def people(heads, rect, confidence=0.20, iou=0.40):
    dense = decode_dense(heads)
    selected = (dense[4] >= confidence) & (dense[4:].argmax(0) == 0)
    x, y, w, h, s = dense[:5, selected]
    boxes = np.stack([x - w / 2, y - h / 2, x + w / 2, y + h / 2], axis=1)
    area = w * h
    order = np.argsort(-s, kind="stable")
    result = []
    pad_x, pad_y, width, height = rect
    while order.size:
        k = order[0]
        a, b, c, d = np.clip(
            (boxes[k] - [pad_x, pad_y, pad_x, pad_y]) / [width, height, width, height], 0, 1
        )
        if a < c and b < d:
            result.append([float(a), float(b), float(c), float(d), float(s[k])])
        lo = np.maximum(boxes[k, :2], boxes[order[1:], :2])
        hi = np.minimum(boxes[k, 2:], boxes[order[1:], 2:])
        intersection = np.maximum(0, hi - lo).prod(axis=1)
        order = order[1:][intersection <= iou * (area[k] + area[order[1:]] - intersection)]
    if len(result) > 100:
        raise ValueError("too many people")
    return result
