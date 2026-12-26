"""V2 offline regressions, do not import a model, camera driver or external service."""

import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from edge.build_config import header
from edge.compare import match, zones
from edge.export import inputs
from edge.post import people, decode_dense
from edge.replay import packet, verify
from spatial.layout import load_layout

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "edge" / "example-room.json"


def logits():
    out = []
    for side in (4, 2, 1):
        coords = np.full((1, 64, side, side), -9, np.float32)
        coords[:, 1::16, :, :] = 9
        out.extend([coords, np.full((1, 80, side, side), -12, np.float32)])
    return out


class OfflineEdgeTests(unittest.TestCase):
    def test_profile_is_same_six_zones(self):
        actual = load_layout(SAMPLE)
        previous = load_layout(ROOT / "config/rooms/sample-camera.json")
        self.assertTrue(actual.explicit)
        for k in ("quad", "points", "pins", "zones", "mapping", "anchor"):
            self.assertEqual(getattr(actual, k), getattr(previous, k))
        self.assertIn("LF_EXPLICIT 1", header(SAMPLE))
        self.assertIn("LF_EXPLICIT 0", header(ROOT / "config/rooms/standard.json"))

    def test_refuse_excess_channels_or_missing_calibration(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "layout.json"
            data = json.loads(SAMPLE.read_text(encoding="utf8"))
            for invalid in (
                dict(data, lamps=data["lamps"] + [[4, 4, 7]]),
                {k: v for k, v in data.items() if k != "quad"},
            ):
                p.write_text(json.dumps(invalid))
                with self.assertRaisesRegex(ValueError, "单板"):
                    header(p)

    def test_rgb_letterbox_and_odd_padding(self):
        bgr = np.full((2, 5, 3), [3, 5, 8], dtype=np.uint8)
        val, rect = inputs(bgr, 9, 10)
        self.assertEqual(rect, [0, 2, 10, 4])
        self.assertEqual(val.shape, (1, 3, 9, 10))
        self.assertEqual(val.dtype, np.float32)
        np.testing.assert_allclose(val[0, :, 2, 0], [8 / 255, 5 / 255, 3 / 255])
        np.testing.assert_allclose(val[0, :, 6, 0], 114 / 255)

    def test_missing_is_not_empty(self):
        for frame in (None, np.zeros((5, 6)), np.zeros((5, 6, 3)), np.zeros((0, 6, 3), np.uint8)):
            with self.assertRaises(ValueError):
                inputs(frame, 32, 32)
        out = logits()
        self.assertEqual(people(out, [0, 0, 32, 32]), [])
        out[0][0, 0, 0, 0] = np.nan
        for bad in (out, out[:4], out[::-1]):
            with self.assertRaises(ValueError):
                decode_dense(bad)

    def test_coordinate_recovery(self):
        out = logits()
        out[1][0, 0, 1, 1] = 4
        box = people(out, [0, 4, 32, 24])[0]
        np.testing.assert_allclose(box[:4], [0.125, 0, 0.625, 2 / 3], atol=0.0001)
        out[1][0, 1, 1, 1] = 5
        self.assertEqual(people(out, [0, 4, 32, 24]), [])

    def test_nms_and_one_to_one(self):
        out = logits()
        out[1][0, 0, 1, 1:3] = [4, 3]
        self.assertEqual(len(people(out, [0, 0, 32, 32], iou=0.4)), 2)
        boxes = people(out, [0, 0, 32, 32], iou=0.25)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(match(boxes, boxes * 2), 1)

    def test_counts_and_outside(self):
        room = load_layout(SAMPLE)
        result = zones([[0.19, 0.48, 0.24, 0.53, 0.95], [0, 0.80, 0.10, 0.95, 0.98]], room)
        self.assertEqual(result, {"counts": [1, 0, 0, 0, 0, 0], "outside": 1})

    def test_line_integrity(self):
        msg = "V5 12 3 1200 1 1 1 1"
        line = packet(msg)
        self.assertEqual(verify(line), msg)
        self.assertEqual(packet("123456789"), b"123456789*29B1\n")
        for bad in (line[:-1], line + line, b"C" + line[1:], line[:-2] + b"x\n"):
            with self.assertRaises(ValueError):
                verify(bad)
