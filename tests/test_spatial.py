"""Deterministic geometry, wiring, perception and control tests for V1.4."""

import csv
import json
import math
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock

from control import Settings, Lighting
from spatial.layout import STANDARD, plan, load_layout, area
from spatial.projection import Camera, Sensor
from spatial.transport import Packet, parse, SpatialBoard, Link
from spatial.runtime import Run, settings
from spatial.audit import check
from communication.protocol import transmit
from pc.send_detect import send_counts
from experiments.spatial_validation import verify_six, verify_geometry, verify_crossing
from run_spatial import arguments

BASE = load_layout()
KNOWN = dict(
    width_m=8,
    depth_m=9,
    seat_rows=6,
    lamps=[[1, 2, 3], [6, 2, 1], [3, 6, 2]],
    quad=[[0, 1], [1, 1], [1, 0], [0, 0]],
)


def preset(key):
    return load_layout(STANDARD.parent / (key + ".json"))


class LayoutTests(unittest.TestCase):
    def test_default_is_six_physical_zones(self):
        self.assertEqual(BASE.n, 6)
        self.assertEqual(BASE.mapping, (1, 2, 3, 4, 5, 6))
        self.assertEqual(
            BASE.points, ((2.0, 1.5), (6.0, 1.5), (2.0, 4.5), (6.0, 4.5), (2.0, 7.5), (6.0, 7.5))
        )
        self.assertEqual(BASE.sizes, (12.0,) * 6)
        self.assertEqual([BASE.locate(x, y) for x, y in BASE.points], [1, 2, 3, 4, 5, 6])

    def test_dimensions_lights_and_seats_act_independently(self):
        auto = dict(width_m=8, depth_m=9, seat_rows=6, lamp_count=6)
        self.assertEqual(plan(auto).points, BASE.points)
        self.assertEqual(plan(dict(**auto, columns=1)).n, 3)
        self.assertEqual(plan({**auto, "depth_m": 3}).n, 2)
        self.assertEqual(plan({**auto, "seat_rows": 2, "columns": 2}).n, 2)
        self.assertEqual(plan({**auto, "lamp_count": 3, "columns": 1}).n, 3)
        self.assertEqual(plan({**auto, "max_zones": 4}).n, 4)
        self.assertEqual(plan({**auto, "channels": 1}).n, 1)
        self.assertEqual(plan({**auto, "target_m2": 24}).n, 3)
        self.assertEqual(plan({**auto, "columns": 1, "mode": "independent"}).n, 6)

    def test_nonuniform_and_prime_counts(self):
        for n in (1, 2, 5, 7, 11, 19, 64):
            room = plan(
                dict(width_m=12, depth_m=17, seat_rows=17, lamp_count=n, mode="independent")
            )
            self.assertEqual((room.n, len(room.points)), (n, n))
            self.assertAlmostEqual(sum(room.sizes), 204)
            self.assertEqual([room.locate(*p) for p in room.points], list(range(1, n + 1)))

    def test_shared_circuit_never_splits(self):
        r = preset("shared")
        self.assertEqual((len(r.points), r.channels, r.n), (12, 6, 6))
        self.assertEqual(r.zones[::2], r.zones[1::2])
        self.assertEqual(r.mapping, BASE.mapping)
        combined = plan({**r.config, "max_zones": 2})
        self.assertEqual(combined.n, 2)
        self.assertTrue(
            all(combined.mapping[p - 1] == combined.zones[i] for i, p in enumerate(combined.pins))
        )

    def test_shared_in_disjoint_positions(self):
        room = plan({**KNOWN, "lamps": [[1, 1, 1], [4, 1, 2], [7, 1, 1]]})
        self.assertEqual(room.zones, (1, 2, 1))
        self.assertEqual(room.locate(1, 5), room.locate(7, 5))

    def test_arrangement_alters_boundaries(self):
        r = plan({**KNOWN, "lamps": [[1, 1, 1], [3, 1, 2]]})
        other = plan({**KNOWN, "lamps": [[1, 1, 1], [7, 1, 2]]})
        self.assertEqual((r.locate(3, 3), other.locate(3, 3)), (2, 1))
        self.assertEqual(r.locate(2, 3), 1)

    def test_uneven_spacing_and_area_conservation(self):
        r = preset("irregular")
        self.assertEqual(r.n, 8)
        self.assertGreater(len(set(round(v, 1) for v in r.sizes)), 3)
        for i, poly in enumerate(r.cells):
            self.assertGreater(area(poly), 0)
            self.assertTrue(
                all(-1e-8 <= x <= r.width + 1e-8 and -1e-8 <= y <= r.depth + 1e-8 for x, y in poly)
            )
            for p in poly:
                self.assertLessEqual(
                    math.dist(p, r.points[i]), min(math.dist(p, q) for q in r.points) + 1e-7
                )
        self.assertAlmostEqual(sum(r.sizes), 100.0)

    def test_unusable_inputs(self):
        for args in [
            dict(width_m=0),
            dict(depth_m=float("inf")),
            dict(seat_rows=False),
            dict(columns=7),
            dict(channels=7),
            dict(target_m2=float("nan")),
            dict(mode="unknown"),
            dict(lamp_count=65),
            dict(anchor="head"),
            dict(quad=[[0, 0], [1, 1], [0, 1], [1, 0]]),
            dict(volts=5),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                plan({**BASE.config, **args})
        for lamps in (
            [],
            [[0, 1, 1], [0, 1, 2]],
            [[1, 1, 2]],
            [[0, 1], [4, 5, 1]],
            [[9, 1]],
            [[1, 1, 0]],
        ):
            with self.assertRaises(ValueError):
                plan({**KNOWN, "lamps": lamps})

    def test_board_refuses_unresolved_or_excess_mapping(self):
        plan(KNOWN).check_board(6)
        for room in [BASE, preset("hall"), preset("shared"), preset("irregular")]:
            with self.assertRaises(ValueError):
                room.check_board(6)
        with self.assertRaises(ValueError):
            plan(KNOWN).check_board(2)


class GeometryTests(unittest.TestCase):
    def test_camera_orientation_and_resolutions(self):
        cam = Camera(BASE)
        self.assertEqual(
            [
                cam.box_zone([0.2 * w, 0.7 * h, 0.3 * w, 0.95 * h], w, h)
                for w, h in [(640, 480), (1920, 1080), (1280, 1280)]
            ],
            [1] * 3,
        )
        self.assertEqual(cam.floor(0, 1), (0, 0))
        self.assertEqual(cam.floor(1, 0), (8, 9))

    def test_anchor_can_change_zone(self):
        box = (20, 30, 30, 82)
        self.assertEqual(Camera(BASE).box_zone(box, 100, 100), 3)
        self.assertEqual(
            Camera(plan({**BASE.config, "anchor": "bottom"})).box_zone(box, 100, 100), 1
        )

    def test_four_corners_and_round_trip(self):
        for quad in (
            [[0.08, 0.9], [0.85, 0.97], [0.68, 0.1], [0.2, 0.21]],
            [[0, 0], [1, 0.1], [0.9, 1], [0.1, 0.91]],
        ):
            cam = Camera(plan({**BASE.config, "quad": quad}))
            for x, y in [(0, 0), (8, 0), (0, 9), (8, 9), (3.6, 6.3), (2, 1.5)]:
                xx, yy = cam.floor(*cam.image(x, y))
                self.assertAlmostEqual(x, xx)
                self.assertAlmostEqual(y, yy)

    def test_boundary_and_outside(self):
        s = Sensor(BASE)
        counts, assigned, skipped = s.assign([(4, 3), (8, 9), (0, 0), (-0.1, 4), (8, 10)])
        self.assertEqual(counts, (2, 0, 0, 0, 0, 1))
        self.assertEqual((len(assigned), skipped), (3, 2))
        with self.assertRaises(ValueError):
            s.assign([(1, 1)] * 101)
        with self.assertRaises(ValueError):
            s.assign([(1, 1), (1, 1)], ids=[1, 1])

    def test_same_id_hysteresis_and_reset(self):
        s = Sensor(BASE, 0.2)

        def at(x):
            return s.assign([(x, 1.5)], ids=[42])[1][0][2]

        self.assertEqual([at(x) for x in (3.98, 4.01, 3.99, 4.05, 4.17)], [1, 1, 1, 1, 2])
        s.reset()
        self.assertEqual(at(3.99), 1)
        s.assign([])
        self.assertEqual(at(4.01), 2)

    def test_independent_projection_grid(self):
        with TemporaryDirectory() as temp:
            evidence = verify_geometry(Path(temp))
        self.assertEqual(sum(r["correct"] for r in evidence if r["method"] == "calibrated"), 2592)

    def test_low_score_does_not_cross_horizontal_boundary(self):
        import importlib.util

        if not importlib.util.find_spec("lap"):
            self.skipTest("可选跟踪依赖")
        from tracking import Tracker

        tracker = Tracker("bytetrack", 4)
        project = lambda b: Camera(BASE).box_zone(b, 100, 100)
        tracker.step(0, [(39, 10, 59, 30, 0.85)], 100, locate=project)
        tracks, keep = tracker.step(0.25, [(41, 10, 61, 30, 0.15)], 100, locate=project)
        self.assertEqual((len(tracks), keep), (1, []))


class SpatialControlTests(unittest.TestCase):
    def test_independent_six_deadlines(self):
        engine = Lighting(settings(BASE, zone_delays=[1, 2, 3, 4, 5, 6]), BASE.mapping)
        self.assertEqual(engine.step(0, (1,) * 6).mask, "111111")
        for i in range(7):
            self.assertEqual(engine.step(i + 1, (0,) * 6).mask, "0" * i + "1" * (6 - i))

    def test_adaptive_and_immediate_manual_pairs(self):
        r = preset("small")
        e = Lighting(settings(r, "adaptive-v2", 5), r.mapping)
        e.step(0, (1, 0, 0))
        self.assertEqual(e.step(1, (0, 1, 0)).remaining, (6, 0, 0))
        self.assertEqual(e.step(2, (0, 0, 1), manual=True, actual="0100").mask, "0100")
        self.assertEqual(e.step(3, (0, 0, 1)).mask, "0101")

    def test_invalid_settings_and_counts(self):
        with self.assertRaises(ValueError):
            settings(BASE, zone_delays=[5] * 3)
        with self.assertRaises(ValueError):
            Lighting(settings(BASE), (1, 2, 3, 4, 5, 5))
        engine = Lighting(settings(BASE), BASE.mapping)
        for c in ((1, 0, 0), (-1, 0, 0, 0, 1, 0), (100, 1, 0, 0, 0, 0)):
            with self.assertRaises(ValueError):
                engine.step(0, c)

    def test_all_64_masks_tcp_and_replay(self):
        with TemporaryDirectory() as temp:
            result = verify_six(Path(temp))
        self.assertEqual(
            (result["cases"], result["independent_on"], result["legacy_extra"]), (64, 192, 96)
        )

    def test_two_tracks_with_jitter_and_occlusion(self):
        with TemporaryDirectory() as temp:
            nearest, stable = verify_crossing(Path(temp))
        self.assertEqual((nearest["wrong_zone_samples"], stable["wrong_zone_samples"]), (3, 0))
        self.assertEqual(stable["occupied_off_samples"], 0)
        self.assertEqual(stable["track_switches"], 1)

    def test_full_capacity_and_manual_64(self):
        room = plan(dict(width_m=32, depth_m=32, seat_rows=16, lamp_count=64, mode="independent"))
        with Run(room, settings(room, "immediate")) as r:
            e = r.tick(0, room.points)
            self.assertTrue(e["ack"])
            self.assertEqual(e["mask"], "1" * 64)
            r.board._control("/mode/manual", "")
            r.board._control("/control", "lamp=64&cmd=off")
            self.assertEqual(r.tick(1, room.points)["mask"], "1" * 63 + "0")
            self.assertIn("error", r.board._control("/control", "lamp=65&cmd=on"))

    def test_nonsequential_wiring_and_status(self):
        room = plan(KNOWN)
        with Run(room, settings(room, "immediate")) as r:
            self.assertEqual(r.tick(0, [(1, 2)])["mask"], "001")
            self.assertEqual(r.tick(1, [(6, 2)])["mask"], "100")
            self.assertEqual(r.board.status()["peopleCount"], [0, 1, 0])

    def test_wire_precision_and_malformed_frames(self):
        p = Packet(3, 9, 3000, (0, 2, 0), (1, 1, 3, 2), "0001")
        self.assertEqual(parse(p.encode()), p)
        for wire in (
            b"V4 1 1 3 1 1 1 0 1",
            b"V4 1 1 3 2 2 100 1 1 2 11",
            b"V4 1 1 3 2 2 1 0 1 1 00",
            b"V4 1 1 3 1 1 -1 1 0",
            b"V4 1 1 3 1 1 1 1 10",
            b"V4 1 1 3 1 1 1 1 0x",
            b"V4 " + b"1" * 524,
        ):
            self.assertIsNone(parse(wire))

    def test_rejected_commands_do_not_change_outputs(self):
        with SpatialBoard(BASE) as b:
            status = b.status()
            send = lambda p: transmit(p, "127.0.0.1", b.tcp_port, 1)
            valid = Packet(
                status["epoch"], 1, status["uptimeMs"], (1, 0, 0, 0, 0, 0), BASE.mapping, "100000"
            )
            for mask in ("110000", "000000"):
                with self.assertRaises(ConnectionError):
                    send(Packet(valid.epoch, 1, valid.stamp, valid.counts, BASE.mapping, mask))
            with self.assertRaises(ConnectionError):
                send(
                    Packet(
                        valid.epoch,
                        1,
                        valid.stamp,
                        valid.counts,
                        tuple(reversed(BASE.mapping)),
                        "000001",
                    )
                )
            with self.assertRaises(ConnectionError):
                send(
                    Packet(valid.epoch, 1, valid.stamp - 3000, valid.counts, BASE.mapping, "100000")
                )
            send(valid)
            with self.assertRaises(ConnectionError):
                send(valid)
            with self.assertRaises(ConnectionError):
                send_counts([0, 0, 0], "127.0.0.1", b.tcp_port)
            self.assertEqual(b.status()["gpioLevels"], [1, 0, 0, 0, 0, 0])

    def test_manual_epoch_race(self):
        with Run(BASE, settings(BASE, "immediate")) as run:
            b = run.board
            run.tick(0, [(1, 1)])
            old = b.status()
            b._control("/mode/manual", "")
            b._control("/control", "lamp=6&cmd=on")
            packet = Packet(
                old["epoch"], old["seq"] + 1, old["uptimeMs"], (0,) * 6, BASE.mapping, "000000"
            )
            with self.assertRaises(ConnectionError):
                transmit(packet, "127.0.0.1", b.tcp_port, 1)
            self.assertEqual(run.tick(1, [])["mask"], "100001")
            b._control("/mode/auto", "")
            self.assertEqual(run.tick(2, [(5, 1)])["mask"], "010000")

    def test_invalid_input_drop_and_gap_restart(self):
        with Run(BASE, settings(BASE, delay=2)) as run:
            run.tick(0, [(1, 1)])
            run.tick(1)
            loss = run.tick(2, fault="inference")
            self.assertEqual((loss["ack"], loss["mask"]), (False, "100000"))
            self.assertEqual(run.tick(3)["remaining"][0], 2)
            self.assertEqual(run.tick(5)["remaining"][0], 2)
            run.board.inject_fault("drop_ack")
            self.assertFalse(run.tick(6)["valid"])
            self.assertEqual(run.tick(7)["remaining"][0], 2)
            self.assertFalse(run.tick(8, [(10, 10)])["ack"])
            self.assertEqual(run.tick(9)["remaining"][0], 2)
            self.assertFalse(run.tick(10, started=time.perf_counter() - 3)["valid"])
            self.assertEqual(run.tick(11)["remaining"][0], 2)

    def test_recompute_rejects_forged_points(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "record"
            with Run(BASE, settings(BASE), directory=path) as run:
                run.tick(0, [(7, 8)])
                run.tick(1, fault="capture")
                run.tick(2)
            self.assertFalse(check(path)["clean"])
            db = sqlite3.connect(path / "events.sqlite3")
            try:
                e = json.loads(db.execute("select event from events where id=1").fetchone()[0])
                e["positions"] = [[1, 1]]
                db.execute("update events set event=? where id=1", (json.dumps(e),))
                db.commit()
            finally:
                db.close()
            with self.assertRaisesRegex(ValueError, "归属不符"):
                check(path)
