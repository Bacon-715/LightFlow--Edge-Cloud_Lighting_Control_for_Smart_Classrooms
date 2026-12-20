"""Deterministic offline regression tests, with optional real-weight checks."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vision import Detector, MODEL_PATH, decode_image


def raw_result(coords, confidence):
    boxes = SimpleNamespace(xyxy=np.asarray(coords), conf=np.asarray(confidence))
    return SimpleNamespace(orig_shape=(1280, 640), boxes=boxes)


class DetectorTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock(predictor=SimpleNamespace(device="cpu"))
        loader = patch("vision.detector._load", return_value=(self.model, "cpu"))
        self.load = loader.start()
        self.addCleanup(loader.stop)
        self.frame = np.zeros((1280, 640, 3), dtype=np.uint8)
        self.detector = Detector(weights=Path(__file__), device="cpu", conf=0.3, iou=0.5, imgsz=320)

    def test_boxes_boundaries_and_parameter_forwarding(self):
        coords = [[0.0, 0.0, 1.0, 400.0], [2.0, 246.0, 3.0, 248.0], [4.0, 486.0, 5.0, 488.0]]
        self.model.return_value = [raw_result(coords, [0.42, 0.53, 0.64])]
        result = self.detector.predict(self.frame)
        self.assertEqual(result.counts, (1, 1, 1))
        self.assertEqual([b.zone for b in result.boxes], [2, 1, 0])
        self.assertEqual(result.boxes[1].xyxy, tuple(coords[1]))
        self.assertEqual(result.boxes[1].confidence, 0.53)
        self.assertEqual(result.device, "cpu")
        self.assertGreaterEqual(result.inference_ms, 0)
        self.assertGreaterEqual(self.detector.load_ms, 0)
        self.model.assert_called_once_with(
            self.frame,
            device="cpu",
            conf=0.3,
            iou=0.5,
            imgsz=320,
            classes=[0],
            max_det=100,
            verbose=False,
            save=False,
        )

    def test_model_loads_once_and_empty_frames_have_valid_results(self):
        self.model.return_value = [raw_result([], [])]
        for _ in range(3):
            result = self.detector.predict(self.frame)
            self.assertEqual(result.counts, (0, 0, 0))
            self.assertEqual(result.boxes, ())
        self.load.assert_called_once()
        self.assertEqual(self.model.call_count, 3)

    def test_invalid_frames_never_reach_inference(self):
        for frame in (None, b"", self.frame[:0], self.frame[:, :, 0], self.frame.astype(float)):
            with self.assertRaises(ValueError):
                self.detector.predict(frame)
        self.model.assert_not_called()

    def test_inference_failure_is_not_an_empty_room(self):
        self.model.side_effect = RuntimeError("model unavailable")
        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            self.detector.predict(self.frame)
        self.model.side_effect = None
        for invalid in (
            [],
            [None],
            [SimpleNamespace(boxes=None)],
            [raw_result([[1, 0, 2, 3]], [float("nan")])],
            [raw_result([[1, 0, 0, 3]], [0.9])],
        ):
            self.model.return_value = invalid
            with self.assertRaises(RuntimeError):
                self.detector.predict(self.frame)

    def test_rejects_invalid_configuration(self):
        for kwargs in (dict(imgsz=0), dict(iou=-1), dict(conf=1.1), dict(device="invalid")):
            with self.assertRaises(ValueError):
                Detector(weights=Path(__file__), **kwargs)
        with self.assertRaises(FileNotFoundError):
            Detector(weights=Path(__file__).with_suffix(".missing"))


def verify_samples():
    """Compare against V1.1 predictions, independently of the manual labels."""
    from pc import detect

    expected = [(6, 7, 7), (6, 4, 0), (0, 0, 0), (1, 5, 5), (6, 10, 7)]
    images = [ROOT / "data" / "test.jpg", *sorted((ROOT / "data" / "testpictures").glob("*.png"))]
    frames = [decode_image(path.read_bytes()) for path in images]
    check = unittest.TestCase()
    check.assertEqual(len(images), len(expected))
    for mode in ("auto", "cpu"):
        detector = Detector(weights=MODEL_PATH, device=mode)
        predictions = [detector.predict(frame) for frame in frames]
        check.assertEqual([p.counts for p in predictions], expected)
        for item in predictions:
            check.assertEqual(len(item.boxes), sum(item.counts))
            check.assertEqual(item.device, str(next(detector.model.model.parameters()).device))
            if mode == "cpu":
                check.assertEqual(item.device, "cpu")
        print(mode, detector.device, [p.counts for p in predictions])
    check.assertEqual([detect.detect_people(path) for path in images], expected)
    print("V1.1 image entry point OK")


if __name__ == "__main__":
    real = "--real" in sys.argv
    if real:
        sys.argv.remove("--real")
    suite = unittest.main(exit=False, verbosity=2)
    if not suite.result.wasSuccessful():
        raise SystemExit(1)
    if real:
        verify_samples()
