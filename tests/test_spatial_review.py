"""Offline V1.4.1 checks. All network traffic goes to the loopback simulator."""

from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from run_spatial import arguments, main
from spatial.audit import check
from spatial.layout import adjacency, load_layout, plan
from spatial.metrics import Scores, evaluate
from spatial.runtime import Run, settings
from spatial.studio import Studio
from experiments.spatial_benchmark import generate
from experiments.spatial_validation import verify_shared_row
from experiments.anchor_study import compare

BASE = load_layout()
STAGGERED = dict(
    width_m=8,
    depth_m=6,
    seat_rows=6,
    lamps=[[0.8, 1, 1], [0.8, 3, 2], [7.2, 3, 2], [0.8, 5, 3]],
    max_zones=2,
    target_m2=4,
)


class Geometry(unittest.TestCase):
    def test_anchor_study_distinguishes_zone_and_outside(self):
        room = plan(dict(BASE.config, quad=[[0, 0.9], [1, 0.9], [1, 0], [0, 0]]))
        boxes = [(20, 65, 30, 95), (20, 42, 30, 70), (62, 11, 70, 24)]
        row = compare(room, boxes, 100, 100)
        self.assertEqual((row["inside_switch"], row["inside_outside_switch"]), (1, 1))
        self.assertEqual((row["center_outside"], row["bottom_outside"]), (0, 1))
        for anchor in ("center", "bottom"):
            self.assertEqual(
                sum(row[anchor + "_" + str(k)] for k in range(1, 7)) + row[anchor + "_outside"], 3
            )

    def test_corner_is_not_an_edge(self):
        self.assertEqual(adjacency(BASE.cells, BASE.points)[0], {1, 2})
        self.assertEqual(BASE.describe()["topology"]["zone_parts"], [1] * 6)

    def test_disconnected_merge_prevented(self):
        old = plan(STAGGERED)
        new = plan(dict(STAGGERED, mode="connected"))
        self.assertEqual(old.describe()["topology"]["zone_parts"], [2, 1])
        self.assertEqual(new.describe()["topology"]["zone_parts"], [1, 1])
        self.assertEqual(new.pins, old.pins)
        self.assertEqual(new.zones, (1, 1, 1, 2))
        self.assertEqual(new.n, old.n)

    def test_split_circuit_stays_indivisible(self):
        r = plan(
            dict(
                width_m=8,
                depth_m=6,
                seat_rows=6,
                mode="connected",
                lamps=[[1, 1, 1], [4, 1, 2], [7, 1, 1]],
            )
        )
        self.assertEqual(r.describe()["topology"], dict(circuit_parts=[2, 1], zone_parts=[2, 1]))
        self.assertEqual(r.mapping, (1, 2))
        self.assertEqual(r.locate(1, 1), r.locate(7, 1))

    def test_connected_ties_use_position(self):
        cfg = dict(STAGGERED, mode="connected")
        a = plan(cfg)
        b = plan(dict(cfg, lamps=cfg["lamps"][::-1]))
        self.assertEqual(a.mapping, b.mapping)
        for x in range(9):
            for y in range(7):
                self.assertEqual(a.locate(x, y), b.locate(x, y))

    def test_stress_summary(self):
        with TemporaryDirectory() as d:
            self.assertEqual(
                verify_shared_row(Path(d)), dict(layouts=12, auto_split=6, connected_split=0)
            )

    def test_export_does_not_replace_input(self):
        with TemporaryDirectory() as d:
            f = Path(d) / "room.json"
            text = json.dumps(BASE.config)
            f.write_text(text)
            with self.assertRaisesRegex(ValueError, "覆盖"):
                main(["--layout", str(f), "--plan", str(f)])
            self.assertEqual(f.read_text(), text)


class FailureRecovery(unittest.TestCase):
    def test_invalid_data_does_not_break_journal(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "run"
            with Run(BASE, settings(BASE, delay=1), directory=path) as run:
                points = [[1, 1]]
                e = run.tick(0, iter(points), ids=[2])
                points[0][0] = 6
                self.assertEqual(e["mask"], "100000")
                self.assertEqual(e["positions"], [[1, 1]])
                for i, (positions, ids) in enumerate(
                    [
                        ([[float("nan"), 1]], None),
                        ([[3, float("inf")]], None),
                        ([[True, 2]], None),
                        ([[1, 2]], [float("nan")]),
                        ([[2, 1], [3, 1]], [9, 9]),
                        (None, None),
                        ([[1, 2]] * 101, None),
                        ([[3]], None),
                    ],
                    1,
                ):
                    event = run.tick(i, positions, ids=ids)
                    self.assertFalse(event["valid"])
                    self.assertTrue(event["readback"])
                    self.assertEqual(event["mask"], "100000")
                    self.assertEqual(run.board.status()["seq"], 1)
                self.assertEqual(run.tick(9)["remaining"][0], 1)
                self.assertEqual(run.tick(10)["mask"], "000000")
            report = check(path)
            self.assertEqual((report["rows"], report["invalid"], report["acks"]), (11, 8, 3))

    def test_gpio_disagreement_blocks_update(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "r"
            with Run(BASE, settings(BASE, "immediate"), directory=path) as r:
                r.tick(0, [(1, 1)])
                bad = dict(r.board.status(), gpioLevels=[0] * 6)
                with patch.object(r.link, "status", return_value=bad):
                    e = r.tick(1, [])
                self.assertFalse(e["valid"] or e["readback"])
                self.assertIn("GPIO", e["error"])
                self.assertEqual(e["mask"], "100000")
                self.assertEqual(r.board.status()["seq"], 1)
                self.assertTrue(r.tick(2, [])["reset"])
            self.assertFalse(check(path)["clean"])

    def test_missing_or_stale_readback_after_ack(self):
        with Run(BASE, settings(BASE, delay=2)) as r:
            status = r.link.status
            for i, fields in enumerate(
                [
                    dict(link="stale"),
                    dict(peopleCount=[True, 0, 0, 0, 0, 0]),
                    dict(gpioLevels=[True, 0, 0, 0, 0, 0]),
                    dict(seq=True),
                ]
            ):
                calls = []

                def modified():
                    calls.append(1)
                    s = status()
                    return dict(s, **fields) if len(calls) == 2 else s

                with patch.object(r.link, "status", side_effect=modified):
                    event = r.tick(i, [(1, 1)])
                self.assertFalse(event["valid"])
                self.assertTrue(event["readback"])
                self.assertEqual(event["mask"], "100000")
            self.assertEqual(r.tick(4, [])["remaining"][0], 2)

    def test_empty_exception_has_auditable_reason(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "run"
            with Run(BASE, settings(BASE), directory=path) as r:
                r.tick(0, [(1, 1)])
                with patch.object(r.link, "status", side_effect=TimeoutError()):
                    e = r.tick(1)
                self.assertEqual(e["error"], "TimeoutError")
                self.assertFalse(e["readback"])
            self.assertEqual(check(path)["invalid"], 1)

    def test_invalid_record_tampering_and_time_guard(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test"
            with Run(BASE, settings(BASE), directory=path) as r:
                with self.assertRaises(ValueError):
                    r.tick(False)
                r.tick(0)
                r.tick(1, fault="offline")
            with closing(sqlite3.connect(path / "events.sqlite3")) as db:
                event = json.loads(db.execute("select event from events where id=2").fetchone()[0])
                event["states"][0] = "empty"
                db.execute("update events set event=? where id=2", (json.dumps(event),))
                db.commit()
            with self.assertRaisesRegex(ValueError, "故障记录异常"):
                check(path)

    def test_fast_forward_preserves_short_gap(self):
        with TemporaryDirectory() as d:
            root = Path(d) / "test"
            args = arguments(["--max-gap", "0.3", "--delay", "2"])
            with Studio(args, root, room=BASE) as studio:

                def action(cmd, **kw):
                    return studio.action(dict(token=1, cmd=cmd, **kw))["live"]["event"]

                action("point", x=1, y=1)
                self.assertEqual(action("empty")["states"][0], "pending")
                self.assertEqual(action("step", seconds=2)["mask"], "000000")
            self.assertTrue(check(root / "layout-001")["clean"])


class Evaluation(unittest.TestCase):
    def test_durations_and_grouped_lamps(self):
        s = Scores([1, 1, 2])
        s.add(1, "00", "00", "00")
        s.add(0.5, "10", "00", "00")
        s.add(2, "10", "10", "10")
        s.add(0.25, "10", "00", "00")
        s.add(0.75, "00", "01", "01")
        r = s.report()
        self.assertEqual(r["false_off"], 1)
        self.assertEqual(r["entry_p95_s"], 0.5)
        self.assertEqual(r["dark_channel_s"], 0.75)
        self.assertEqual(r["idle_channel_s"], 0.75)
        self.assertEqual(r["lamp_s"], 4.75)
        self.assertEqual(r["channel_on_s"], 2.75)
        self.assertEqual(r["demand_f1"], round(4 / 5.5, 6))

    def test_missed_entry_never_counts_as_instant(self):
        s = Scores([1])
        for truth in "0101":
            s.add(1, truth, "0", "0")
        self.assertEqual((s.report()["missed"], s.report()["incomplete"]), (1, 1))
        self.assertIsNone(s.report()["entry_mean_s"])
        self.assertEqual(s.report()["false_off"], 0)

    def test_known_hold_unknown_and_manual(self):
        s = Scores([1])
        s.add(2, "1", None, "1")
        s.add(3, "1", None, None)
        s.add(4, "1", "0", "0", manual=True)
        s.add(8, "1", "1", "1", gap=True)
        r = s.report()
        self.assertEqual((r["lamp_s"], r["evaluated_s"], r["dark_channel_s"]), (2, 2, 0))
        self.assertEqual((r["unknown_output_s"], r["manual_s"], r["gap_s"]), (3, 4, 8))
        self.assertIsNone(r["demand_f1"])

    def test_template_join_and_no_label_claims(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "test"
            file = Path(d) / "labels.csv"
            with Run(BASE, settings(BASE, "immediate"), directory=path) as r:
                r.tick(0)
                r.tick(0.5, [(1, 1)])
                r.tick(1.5, fault="capture")
                r.tick(2)
                r.tick(8)
            report = evaluate(path, template=file)["summary"]
            self.assertIsNone(report["dark_channel_s"])
            self.assertIsNone(report["demand_f1"])
            self.assertIsNone(report["false_off"])
            self.assertEqual((report["lamp_s"], report["gap_s"]), (1.5, 6))
            with self.assertRaises(FileExistsError):
                evaluate(path, template=file)
            with file.open(encoding="utf-8-sig", newline="") as h:
                rows = list(csv.reader(h))

            def save():
                with file.open("w", encoding="utf-8-sig", newline="") as h:
                    csv.writer(h).writerows(rows)

            for row, label in zip(rows[1:], ["000000", "100000", "100000", "000000", ""]):
                row[-1] = label
            save()
            report = evaluate(path, labels=file)["summary"]
            self.assertEqual(
                (report["demand_f1"], report["false_off"], report["evaluated_s"]), (1, 0, 2)
            )
            rows[1][-1] = "0"
            save()
            with self.assertRaisesRegex(ValueError, "6 位"):
                evaluate(path, labels=file)
            rows[1][4] = rows[2][4]
            save()
            with self.assertRaisesRegex(ValueError, "错位"):
                evaluate(path, labels=file)

    def test_synthetic_conservation_and_determinism(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "results"
            result = generate(out)
            baseline = result["summary"]["always"]
            self.assertEqual(baseline["lamp_s"], 8640)
            for row in result["summary"].values():
                self.assertEqual(row["lamp_s"] + row["dark_channel_s"] - row["idle_channel_s"], 473)
                self.assertEqual(row["entries"], 9)
            self.assertEqual(result["summary"]["delay"]["false_off"], 1)
            self.assertEqual(result["summary"]["v2"]["false_off"], 0)
            self.assertEqual(result["summary"]["v2"]["dark_channel_s"], 6)
            self.assertEqual(result["delays"][3]["lamp_s"], result["summary"]["delay"]["lamp_s"])
            self.assertTrue((out / "照明策略对照.html").exists())
            with self.assertRaises(FileExistsError):
                generate(out)
