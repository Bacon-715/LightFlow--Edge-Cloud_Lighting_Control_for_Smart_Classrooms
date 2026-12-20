import csv
import importlib.util
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np

import pipeline
from run_video import arguments
from tracking import Tracker, Track, TrackedDetector, DEFAULT_WEAK_LIMIT
from vision import Box, Detection

LAP = importlib.util.find_spec("lap") is not None
SCIPY = importlib.util.find_spec("scipy") is not None
STRONG = (20.0, 40.0, 40.0, 70.0, 0.9)
WEAK = STRONG[:4] + (0.15,)
FRAME = np.zeros((100, 100, 3), np.uint8)


def prediction(boxes):
    return Detection((len(boxes), 0, 0), tuple(Box(b[:4], b[4], 0) for b in boxes), 1.0, "cpu")


class AdapterTests(unittest.TestCase):
    def test_invalid_boxes_time_and_options(self):
        engine = Tracker("none", 4)
        for box in [(0, 1, 1, 2, float("nan")), (0, 1, 2, 1, 0.5), (1,)]:
            with self.assertRaises(ValueError):
                engine.step(0, [box], 100)
        engine.step(0, [], 100)
        with self.assertRaises(ValueError):
            engine.step(0, [WEAK], 100)
        for kwargs in ({"low": 0.4}, {"max_gap": 0}, {"weak_limit": -1}):
            with self.assertRaises(ValueError):
                Tracker("none", 4, **kwargs)
        self.assertEqual(arguments([]).weak_limit, DEFAULT_WEAK_LIMIT)
        self.assertEqual(arguments([]).tracker, "none")
        self.assertEqual(arguments([]).policy, "delay")

    @unittest.skipUnless(SCIPY, "SORT needs scipy")
    def test_sort_never_outputs_prediction_without_measurement(self):
        engine = Tracker("sort", 4)
        tr, keep = engine.step(0, [WEAK, STRONG], 100)
        self.assertEqual((tr[0].index, keep), (1, [1]))
        self.assertEqual(engine.step(0.25, [], 100), ([], []))
        self.assertEqual(engine.step(0.5, [STRONG], 100)[1], [0])

    @unittest.skipUnless(SCIPY, "matching needs scipy")
    def test_iou_assignment_and_empty_sets(self):
        from tracking.sort import matches

        first = STRONG[:4]
        second = (35, 40, 55, 70)
        self.assertEqual(matches([first, second], [second, first], 0.5), [(0, 1), (1, 0)])
        self.assertEqual(matches([], [first], 0.5), [])
        self.assertEqual(matches([first], [], 0.5), [])
        self.assertEqual(matches([first], [second], 0.5), [])

    @unittest.skipUnless(SCIPY, "metrics need scipy")
    def test_coverage_denominator_counts_misses(self):
        from experiments.association import Sample, evaluate_tracks, scores

        truth = STRONG[:4] + (35,)
        seq = [Sample(t, (), (truth,)) for t in range(5)]
        tr = [
            ([Track(n, truth[:4], 0)] if n else [], None, None, None, None)
            for n in (1, 1, 2, None, 6)
        ]
        counts = evaluate_tracks(seq, tr, 100)
        row = scores(counts, "sort")
        self.assertEqual((row["adjacent"], row["same_id"], row["changed_id"]), (4, 1, 1))
        self.assertEqual((row["id_coverage_pct"], row["switch_pct"]), (25, 50))
        self.assertIsNone(scores(counts, "none")["switch_pct"])

    @unittest.skipUnless(SCIPY, "SORT needs scipy")
    def test_bad_frame_restarts_tracking(self):
        detector = Mock()
        detector.predict.return_value = prediction([STRONG])
        active = TrackedDetector(detector, Tracker("sort", 4))
        pipeline.process(FRAME, active, None, at=0)
        row, _ = pipeline.process(None, active, None, at=0.25)
        self.assertEqual(row["error_type"], "capture")
        self.assertNotIn("tracking", row)
        row, _ = pipeline.process(FRAME, active, None, at=0.5)
        self.assertTrue(json.loads(row["tracking"])["reset"])
        detector.predict.side_effect = RuntimeError("inference")
        row, _ = pipeline.process(FRAME, active, None, at=0.75)
        self.assertEqual(row["error_type"], "inference")
        self.assertNotIn("front_count", row)

    def test_inconsistent_detector_output_never_becomes_zero(self):
        detector = Mock()
        detector.predict.return_value = Detection((1, 0, 0), (), 1.0, "cpu")
        active = TrackedDetector(detector, Tracker("none", 4))
        controller = Mock()
        row, _ = pipeline.process(FRAME, active, controller, at=0)
        self.assertEqual(row["error_type"], "inference")
        controller.apply.assert_not_called()

    @unittest.skipUnless(SCIPY, "SORT needs scipy")
    def test_tracking_audit_rejects_consistently_tampered_logs(self):
        from test_video import synthetic_video
        from audit_run import audit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "weights"
            fixture.write_text("mock")
            obj = Mock(device="cpu", load_ms=1.0)
            obj.predict.return_value = prediction([STRONG])
            args = arguments(
                ["--tracker", "sort", "--policy", "adaptive-v2", "--limit", "5", "--fast"]
            )
            path = root / "run"
            with (
                patch.object(pipeline, "Detector", return_value=obj),
                patch.object(pipeline, "MODEL_PATH", fixture),
                patch.object(pipeline, "make_demo", synthetic_video),
            ):
                pipeline.run(args, path)
            self.assertTrue(audit(path)["passed"])
            file = path / "frames.csv"
            with file.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            rec = json.loads(rows[-1]["tracking"])
            rec["tracks"][0][0] += 1
            rows[-1]["tracking"] = json.dumps(rec)
            with file.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            with closing(sqlite3.connect(path / "frames.sqlite3")) as db:
                db.execute("UPDATE frames SET tracking=? WHERE frame_id=5", (rows[-1]["tracking"],))
                db.commit()
            self.assertIn("跟踪关联", audit(path)["issues"][0])


@unittest.skipUnless(LAP and SCIPY, "requires pc/requirements-tracking.txt")
class StreamTests(unittest.TestCase):
    def test_high_entry_always_lights_and_weak_alone_never_starts(self):
        for name in ("bytetrack", "botsort"):
            engine = Tracker(name, 4)
            self.assertEqual(engine.step(0, [WEAK], 100), ([], []))
            self.assertEqual(engine.step(0.25, [STRONG], 100)[1], [0])
            engine.step(0.5, [STRONG], 100)
            self.assertEqual(engine.step(0.75, [WEAK], 100)[1], [0])
            self.assertEqual(engine.step(1, [], 100), ([], []))
            self.assertEqual(engine.step(1.25, [WEAK], 100)[1], [])

    def test_budget_and_reacquisition(self):
        for name in ("bytetrack", "botsort"):
            for limit in (0, 1, 30):
                engine = Tracker(name, 2, weak_limit=limit)
                engine.step(0, [STRONG], 100)
                for i in range(2 * limit + 2):
                    tr, keep = engine.step((i + 1) / 2, [WEAK], 100)
                    self.assertEqual(len(tr), 1)
                    self.assertEqual(keep, [0] if i < 2 * limit else [])
                engine.step(limit + 2, [STRONG], 100)
                self.assertEqual(engine.step(limit + 2.5, [WEAK], 100)[1], [0] if limit else [])

    def test_gap_and_zone_change_cancel_weak_support(self):
        engine = Tracker("bytetrack", 4)
        engine.step(0, [STRONG], 100)
        self.assertEqual(engine.step(2, [WEAK], 100)[1], [])
        engine.restart()
        engine.step(0, [(20, 18, 40, 58, 0.9)], 100)
        tr, keep = engine.step(0.25, [(20, 19, 40, 59, 0.15)], 100)
        self.assertEqual((len(tr), keep), (1, []))

    def test_secondary_association_changes_outputs(self):
        from experiments.association import Sample, run_method

        seq = [Sample(i / 4, (b,)) for i, b in enumerate([STRONG, STRONG, WEAK])]
        self.assertEqual(list(run_method(seq, 100, 4, "byte-high"))[-1][2], (0, 0, 0))
        self.assertEqual(list(run_method(seq, 100, 4, "bytetrack"))[-1][2], (1, 0, 0))
