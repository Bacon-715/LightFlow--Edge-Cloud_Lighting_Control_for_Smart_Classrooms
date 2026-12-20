"""Offline comparisons never treat detector outputs as occupancy labels."""

from pathlib import Path
import csv
import json
from tempfile import TemporaryDirectory
import unittest

from experiments.compare import save_csv
from experiments.replay import replay


class ReplayTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = folder
        self.output = folder / "strategies"
        (folder / "config.json").write_text(
            json.dumps(dict(source_type="video", source_fps=2, rate=2))
        )
        (folder / "summary.json").write_text(
            json.dumps(dict(reason="eof", loops_completed=0, rows=3, errors=0))
        )
        save_csv(
            folder / "frames.csv",
            [
                dict(
                    frame_id=i,
                    cycle=0,
                    source_frame=i,
                    detection_valid=1,
                    error_type="",
                    front_count=int(i == 1),
                    middle_count=0,
                    back_count=0,
                )
                for i in (1, 2, 3)
            ],
        )

    def test_unlabelled_run_reports_only_observables(self):
        records = replay(self.path, self.output)
        self.assertEqual(len(records), 16)
        self.assertNotIn("false_off_events", records[0])
        self.assertEqual(records[0]["lamp_switches"], 4)
        self.assertEqual(records[0]["lamp_seconds"], 1)
        self.assertTrue(all(r["signals_sha256"] == records[0]["signals_sha256"] for r in records))

    def test_missing_labels_fail_closed(self):
        replay(self.path, self.output)
        with self.assertRaises(ValueError):
            replay(self.path, self.output, self.output / "occupancy-template.csv")

    def test_labelled_miss(self):
        replay(self.path, self.output)
        original = self.output / "occupancy-template.csv"
        with original.open(encoding="utf-8-sig") as f:
            labels = list(csv.DictReader(f))
        for r in labels:
            r.update(front=1, middle=0, back=0)
        labelled = self.output / "truth.csv"
        save_csv(labelled, labels)
        results = {r["strategy"]: r for r in replay(self.path, self.output, labelled)}
        self.assertEqual(results["immediate"]["false_off_zone_s"], 0.5)
        self.assertEqual(results["delay-60"]["false_off_events"], 0)
        labels[0]["source_frame"] = 50
        save_csv(labelled, labels)
        with self.assertRaises(ValueError):
            replay(self.path, self.output, labelled)
