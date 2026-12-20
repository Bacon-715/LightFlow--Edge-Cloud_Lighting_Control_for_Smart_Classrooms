"""Audit regression checks using only in-memory databases and CSV streams."""

import csv
from io import StringIO
import json
from pathlib import Path
import sqlite3
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import audit_run
from experiment import COLUMNS


class AuditTests(unittest.TestCase):
    def run_audit(self, updates=None, csv_updates=None):
        row = dict(
            frame_id=1,
            timestamp="2026-01-01T00:00:00.100+08:00",
            cycle=0,
            source_frame=1,
            elapsed_s=0.12,
            front_count=1,
            middle_count=0,
            back_count=0,
            confidence=0.9,
            inference_ms=10.0,
            communication_ms=5.0,
            response_ms=20.0,
            lamp_states="110000",
            control_mode="auto",
            detection_valid=1,
            ack=1,
            device="cpu",
            boxes="[[0,0,1,1,0.9,0]]",
        )
        row.update(updates or {})
        config = dict(started="2026-01-01T00:00:00.000+08:00", target="simulator")
        summary = dict(
            finished="2026-01-01T00:00:00.500+08:00",
            elapsed_s=0.5,
            effective_hz=2.0,
            rows=1,
            valid=1,
            errors=0,
            invalid_sent=0,
            acks=1,
            reason="eof",
        )
        for key in audit_run.TIMES:
            summary[key] = dict.fromkeys(("mean", "max", "p95"), row[key])
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE frames (" + ",".join(f"{k} {v}" for k, v in COLUMNS.items()) + ")")
        db.execute(
            "INSERT INTO frames VALUES (" + ",".join("?" for _ in COLUMNS) + ")",
            [row.get(k) for k in COLUMNS],
        )
        db.execute("CREATE TABLE run_info (key TEXT PRIMARY KEY, value TEXT)")
        db.executemany(
            "INSERT INTO run_info VALUES (?, ?)",
            [("config", json.dumps(config)), ("summary", json.dumps(summary))],
        )
        file = StringIO()
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerow(row | (csv_updates or {}))
        file.seek(0)
        report = dict(issues=[], soak=False)
        audit_run.inspect(db, file, config, summary, report)
        return report

    def test_valid_auto_and_manual(self):
        self.assertEqual(self.run_audit()["issues"], [])
        self.assertEqual(
            self.run_audit(dict(control_mode="manual", lamp_states="011100"))["issues"], []
        )

    def test_invalid_csv_and_sequence(self):
        with self.assertRaisesRegex(ValueError, "CSV"):
            self.run_audit(csv_updates=dict(middle_count=4))
        with self.assertRaisesRegex(ValueError, "frame_id"):
            self.run_audit(dict(frame_id=3))

    def test_control_mismatch(self):
        with self.assertRaisesRegex(ValueError, "灯态"):
            self.run_audit(dict(lamp_states="000011"))
        self.assertTrue(any("回执" in s for s in self.run_audit(dict(ack=0))["issues"]))

    def test_invalid_detection_with_command_fails(self):
        with self.assertRaisesRegex(ValueError, "无效帧"):
            self.run_audit(dict(detection_valid=0, error_type="inference"))

    def test_soak_thresholds(self):
        metrics = dict(
            target="simulator",
            elapsed_s=7200,
            wall_elapsed_s=7200,
            valid=14400,
            response_ms={"max": 1000},
            leading_gap_s=2,
            trailing_gap_s=2,
            max_gap_s=2,
            max_clock_gap_s=2,
        )
        boundary = dict(metrics, issues=[])
        audit_run.check_soak(boundary, 200)
        self.assertEqual(boundary["issues"], [])
        for change in (
            {"wall_elapsed_s": 7199},
            {"elapsed_s": 7199.999},
            {"valid": 14399},
            {"response_ms": {"max": 1001}},
            {"max_gap_s": 2.01},
            {"max_clock_gap_s": 3},
            {"leading_gap_s": 4},
            {"trailing_gap_s": 8},
            {"target": "offline"},
            {},
        ):
            with self.subTest(change=change):
                report = dict(metrics | change, issues=[])
                audit_run.check_soak(report, 200 if change else 200.0001)
                self.assertTrue(report["issues"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
