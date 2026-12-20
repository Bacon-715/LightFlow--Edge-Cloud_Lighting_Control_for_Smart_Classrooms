"""Local V1.3 integration tests. The camera is replaced with a deterministic frame supplier."""

from contextlib import closing
import csv
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from audit_run import audit
from communication import Controller
from experiment import Journal
import pipeline
from run_video import arguments
from simulator import Simulator
from video_source import Capture
from vision import Box, Detection
from web import Dashboard


FRAME = np.zeros((120, 120, 3), np.uint8)
PRESENT = Detection((1, 0, 0), (Box((5.0, 60.0, 80.0, 115.0), 0.85, 0),), 12.5, "cpu")
EMPTY = Detection((0, 0, 0), (), 15.0, "cpu")


def synthetic_video(path, tail_seconds=0):
    """Keep the 8 fps, 96-frame schedule without requiring private classroom images."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 8, (120, 120))
    try:
        if not writer.isOpened():
            raise RuntimeError("MJPEG encoder unavailable")
        for _ in range(96 + 8 * tail_seconds):
            writer.write(FRAME)
    finally:
        writer.release()
    return path


def detector():
    obj = Mock(device="cpu", load_ms=3.5)
    obj.predict.return_value = PRESENT
    return obj


class Camera:
    """A tiny prerecorded stream offered through the VideoCapture API."""

    def __init__(self, success):
        self.ok = success
        self.released = False

    def isOpened(self):
        return True

    def set(self, *args):
        return True

    def get(self, prop):
        return 25.0

    def read(self):
        return (True, FRAME) if self.ok else (False, None)

    def release(self):
        self.released = True


class VideoTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        fixture = self.temp / "mock-model.txt"
        fixture.write_bytes(b"LightFlow detector test double")
        self.enterContext(patch.object(pipeline, "MODEL_PATH", fixture))
        self.enterContext(patch.object(pipeline, "make_demo", synthetic_video))
        self.path = self.temp / "本机测试"
        self.sim = self.enterContext(Simulator())
        self.control = Controller("127.0.0.1", self.sim.tcp_port, self.sim.http_port, timeout=0.3)
        self.detector = detector()

    def test_no_command_on_invalid_or_failed_detection(self):
        self.control.apply((1, 0, 0))
        before = self.sim.status()
        self.detector.predict.side_effect = RuntimeError("test failure")
        for frame in (None, FRAME):
            row, result = pipeline.process(frame, self.detector, self.control)
            self.assertIsNone(result)
            self.assertEqual(row["detection_valid"], 0)
            self.assertNotIn("ack", row)
            self.assertNotIn("front_count", row)
            after = self.sim.status()
            for k, v in before.items():
                if k != "uptimeMs":
                    self.assertEqual(after[k], v)
        self.detector.predict.side_effect = None
        self.detector.predict.return_value = EMPTY
        row, _ = pipeline.process(FRAME, self.detector, self.control)
        self.assertEqual((row["detection_valid"], row["ack"], row["lamp_states"]), (1, 1, "000000"))

    def test_bad_result_is_not_a_command(self):
        self.detector.predict.return_value = Detection((2, 0, 0), PRESENT.boxes, 1.0, "cpu")
        row, _ = pipeline.process(FRAME, self.detector, self.control)
        self.assertEqual(row["error_type"], "inference")
        self.assertNotIn("ack", row)
        self.assertEqual(self.sim.changes(), [])

    def test_lost_ack_and_recovery(self):
        self.sim.inject_fault("drop_ack")
        row, _ = pipeline.process(FRAME, self.detector, self.control)
        self.assertEqual(
            (row["detection_valid"], row["ack"], row["error_type"]), (1, 0, "communication")
        )
        self.assertEqual(row["lamp_states"], "110000")
        self.assertEqual(pipeline.process(FRAME, self.detector, self.control)[0]["ack"], 1)

    def test_camera_disconnect_then_reopen(self):
        cameras = [Camera(False), Camera(True)]
        factory = Mock(side_effect=cameras)
        with Capture(0, factory=factory) as cap:
            self.assertIsNotNone(cap.read()[1])
            self.assertTrue(cameras[0].released)
            self.assertIs(cap.read()[0], FRAME)
            self.assertEqual((cap.index, cap.failures), (1, 0))
        self.assertEqual(factory.call_count, 2)
        self.assertTrue(cameras[1].released)

    def test_camera_retry_limit(self):
        args = arguments(["--camera", "0", "--camera-retries", "1"])
        j = Journal(self.path, {})
        try:
            with Capture(0, retries=args.camera_retries, factory=lambda _: Camera(False)) as cap:
                reason = pipeline.stream(
                    args, cap, self.detector, self.control, j, None, time.monotonic()
                )
        finally:
            stats = j.close(0.5, "capture_failed", 0)
        self.assertEqual(reason, "capture_failed")
        self.assertEqual((stats["rows"], stats["invalid_sent"], stats["valid"]), (2, 0, 0))
        self.detector.predict.assert_not_called()
        self.assertEqual(self.sim.changes(), [])

    def test_two_loops_and_stride(self):
        args = arguments(["--loop", "--fast", "--limit", "50", "--rate", "8", "--stride", "2"])
        with patch.object(pipeline, "Detector", return_value=self.detector):
            summary = pipeline.run(args, self.path)
        self.assertEqual(
            (summary["reason"], summary["acks"], summary["loops_completed"]), ("limit", 50, 1)
        )
        self.assertTrue(audit(self.path)["passed"])
        with closing(sqlite3.connect(self.path / "frames.sqlite3")) as db:
            rows = db.execute("SELECT cycle,source_frame FROM frames ORDER BY frame_id").fetchall()
        self.assertEqual(rows[-3:], [(0, 95), (1, 1), (1, 3)])

    def test_offline_and_directory_collision(self):
        args = arguments(["--target", "offline", "--fast", "--limit", "3"])
        with (
            patch.object(pipeline, "Detector", return_value=self.detector),
            patch("communication.send_counts") as send,
        ):
            pipeline.run(args, self.path)
            with self.assertRaises(FileExistsError):
                pipeline.run(args, self.path)
        send.assert_not_called()
        self.assertTrue(audit(self.path)["passed"])

    def test_recompute_when_csv_and_database_have_same_incorrect_countdown(self):
        args = arguments(["--fast", "--limit", "3"])
        self.detector.predict.side_effect = [EMPTY, PRESENT, EMPTY, EMPTY]
        with patch.object(pipeline, "Detector", return_value=self.detector):
            pipeline.run(args, self.path)
        self.assertTrue(audit(self.path)["passed"])
        path = self.path / "frames.csv"
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        decision = json.loads(rows[-1]["decision"])
        self.assertEqual(decision["remaining"][0], 59.75)
        decision["remaining"][0] = 0
        rows[-1]["decision"] = json.dumps(decision)
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with closing(sqlite3.connect(self.path / "frames.sqlite3")) as db:
            db.execute("UPDATE frames SET decision=? WHERE frame_id=3", (rows[-1]["decision"],))
            db.commit()
        report = audit(self.path)
        self.assertFalse(report["passed"])
        self.assertIn("策略复算", report["issues"][0])

    def test_explicit_external_controller(self):
        args = arguments(
            [
                "--target",
                "board",
                "--host",
                "127.0.0.1",
                "--tcp-port",
                str(self.sim.tcp_port),
                "--http-port",
                str(self.sim.http_port),
                "--limit",
                "3",
                "--fast",
            ]
        )
        with patch.object(pipeline, "Detector", return_value=self.detector):
            pipeline.run(args, self.path)
        self.assertTrue(audit(self.path)["passed"])
        self.assertEqual(self.sim.status()["gpioLevels"], [1, 1, 0, 0, 0, 0])

    def test_inference_failures_terminate(self):
        self.detector.predict.side_effect = [PRESENT] + [RuntimeError("failure")] * 5
        args = arguments(["--fast", "--limit", "9"])
        with patch.object(pipeline, "Detector", return_value=self.detector):
            summary = pipeline.run(args, self.path)
        self.assertEqual(
            (summary["reason"], summary["invalid_sent"], summary["acks"]),
            ("inference_failed", 0, 0),
        )
        self.assertFalse(audit(self.path)["passed"])

    def test_local_preview_stale_data_and_controls(self):
        with Dashboard(0, self.sim) as web:

            def req(path, method="GET", origin=""):
                with closing(HTTPConnection(web.address, timeout=3)) as c:
                    c.request(method, path, headers={"Origin": origin})
                    r = c.getresponse()
                    return r.status, r.read()

            web.update({"frame_id": 1, "timestamp": "2026-01-01T12:00:00"}, FRAME, 3)
            self.assertEqual(req("/frame.jpg")[0], 200)
            web.update(
                {"frame_id": 2, "timestamp": "2026-01-01T12:00:01", "error_type": "capture"},
                None,
                0,
            )
            self.assertEqual(req("/frame.jpg")[0], 204)
            self.assertEqual(req("/action/pause", "POST")[0], 403)
            self.assertEqual(req("/action/pause", "POST", web.url.rstrip("/"))[0], 200)
            self.assertTrue(json.loads(req("/live")[1])["paused"])
            self.assertEqual(req("/action/resume", "POST", web.url.rstrip("/"))[0], 200)
            self.assertFalse(web.paused.is_set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
