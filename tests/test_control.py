"""Control invariants, including the boundary instant where a delay expires."""

import json
from pathlib import Path
import sys
import unittest
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from control import Settings, Lighting, DARK
from communication.protocol import Frame, Gate, parse, transmit
from communication.temporal import TemporalController
from simulator import Simulator
from pc.send_detect import send_counts
from run_video import arguments
from experiments.compare import evaluate, POLICIES, rank
from experiments.scenarios import SCENES

EMPTY = (0, 0, 0)
FRONT = (1, 0, 0)


class PolicyTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(Settings(), Settings.from_args(arguments([])))
        self.assertEqual(Settings().delays, (60, 60, 60))
        self.assertEqual(
            Settings.from_args(arguments(["--zone-delays", "1", "2", "3"])).delays, (1, 2, 3)
        )

    def test_validation(self):
        for kwargs in [
            dict(policy="unknown"),
            dict(delays=(5,)),
            dict(delays=(0, 1, 2)),
            dict(window=4),
            dict(max_gap=float("nan")),
        ]:
            with self.assertRaises(ValueError):
                Settings(**kwargs)
        engine = Lighting()
        for counts in [(True, 0, 0), (1, 2), (-1, 0, 0), (50, 51, 0)]:
            with self.assertRaises(ValueError):
                engine.step(0, counts)
        engine.step(0, FRONT)
        with self.assertRaises(ValueError):
            engine.step(0, EMPTY)
        self.assertEqual(engine.mask, "110000")

    def test_three_independent_deadlines(self):
        engine = Lighting(Settings(delays=(1, 2, 3)))
        self.assertEqual(engine.step(0, (1, 1, 1)).mask, "111111")
        self.assertEqual(engine.step(1, EMPTY).remaining, (1, 2, 3))
        self.assertEqual(engine.step(2, EMPTY).mask, "001111")
        self.assertEqual(engine.step(3, EMPTY).mask, "000011")
        self.assertEqual(engine.step(4, EMPTY).mask, DARK)

    def test_seen_at_deadline_has_priority(self):
        engine = Lighting(Settings(delays=(1,) * 3))
        engine.step(0, FRONT)
        engine.step(1, EMPTY)
        self.assertEqual(engine.step(2, FRONT).states[0], "occupied")
        self.assertEqual(engine.step(3, EMPTY).remaining[0], 1)
        self.assertEqual(engine.step(3.999, EMPTY).mask, "110000")
        self.assertEqual(engine.step(4, EMPTY).mask, DARK)

    def test_unknown_and_gap_restart_timer(self):
        engine = Lighting(Settings(delays=(1,) * 3))
        engine.step(0, FRONT)
        engine.step(1, EMPTY)
        self.assertEqual(engine.step(2, None).states[0], "invalid")
        self.assertEqual(engine.step(3, EMPTY).remaining[0], 1)
        self.assertEqual(engine.step(5, EMPTY).remaining[0], 1)
        self.assertEqual(engine.step(6, EMPTY, reset=True).remaining[0], 1)
        self.assertEqual(engine.step(7, EMPTY).mask, DARK)

    def test_partial_manual_output_is_preserved(self):
        engine = Lighting()
        self.assertEqual(engine.step(0, FRONT, actual="100010", manual=True).mask, "100010")
        self.assertEqual(engine.step(1, EMPTY).mask, "100010")
        self.assertEqual(engine.step(2, FRONT).mask, "110010")

    def test_voting_and_reacquisition(self):
        engine = Lighting(Settings("vote", (5,) * 3))
        engine.step(0, FRONT)
        self.assertEqual(engine.step(1, EMPTY).reason[0], "voting")
        self.assertIsNone(engine.step(2, EMPTY).remaining[0])
        self.assertEqual(engine.step(3, EMPTY).remaining[0], 5)
        self.assertEqual(engine.step(4, FRONT).reason[0], "positive")

    def test_adaptive_only_extends_recently_recovered_zone(self):
        engine = Lighting(Settings("adaptive", (5,) * 3))
        engine.step(0, (1, 1, 0))
        engine.step(1, (0, 1, 0))
        engine.step(2, (1, 1, 0))
        for t in (3, 4, 5):
            d = engine.step(t, EMPTY)
        self.assertEqual(d.reason[:2], ("extended", "waiting"))
        self.assertEqual(d.remaining[:2], (9, 5))
        self.assertEqual(engine.step(6, None).mask, "111100")
        for t in (7, 8, 9):
            d = engine.step(t, EMPTY)
        self.assertEqual(d.remaining[:2], (5, 5))


class ProtocolTests(unittest.TestCase):
    def test_wire(self):
        for p in [Frame(1, 1, 2000), Frame(1, 2, 2001, FRONT, "110000")]:
            self.assertEqual(parse(p.encode()), p)
        for raw in [
            b"P3 1 2 -1",
            b"V3 1 2 3 99 2 0 000000",
            b"V3 2 3 4 1 0 0 11000x",
            b"V3 2 3 4 1 0 0 11000",
            b"P3 2 3 4 0",
            b"P3 1 2 3\x00",
        ]:
            self.assertIsNone(parse(raw))

    def test_epoch_order_freshness_and_output(self):
        gate = Gate()

        def check(seq, stamp, counts=None, mask=None):
            return gate.accept(Frame(gate.epoch, seq, stamp, counts, mask), 5000, False, DARK)

        self.assertFalse(check(1, 2999))
        self.assertFalse(check(1, 5001))
        self.assertFalse(check(2, 4000))
        self.assertTrue(check(1, 4000))
        self.assertFalse(check(1, 4000))
        self.assertFalse(check(2, 3999))
        self.assertFalse(check(2, 4000, FRONT, "100000"))
        self.assertFalse(check(2, 4000, EMPTY, "110000"))
        self.assertTrue(check(2, 4000, FRONT, "110000"))
        self.assertEqual(gate.link(7000), "online")
        self.assertEqual(gate.link(7001), "stale")
        old = gate.epoch
        gate.rotate()
        self.assertFalse(gate.accept(Frame(old, 1, 5000), 5000, False, DARK))

    def setUp(self):
        sim = self.enterContext(Simulator())
        self.sim = sim
        self.controller = TemporalController(
            "127.0.0.1", sim.tcp_port, sim.http_port, timeout=1, settings=Settings(delays=(2,) * 3)
        )
        self.controller.heartbeat()

    def send(self, t, counts=EMPTY):
        return self.controller.apply_at(counts, t, perf_counter())

    def test_raw_counts_do_not_rewrite_held_lamps(self):
        self.send(0, FRONT)
        self.assertEqual(self.send(1)["lamp_states"], "110000")
        self.assertEqual(self.sim.status()["peopleCount"], [0, 0, 0])
        self.assertEqual(self.send(2)["ack"], 1)
        self.assertEqual(self.send(3)["lamp_states"], DARK)

    def test_heartbeat_is_not_a_vacancy(self):
        self.send(0, FRONT)
        self.controller.heartbeat()
        self.assertEqual(self.sim.status()["peopleCount"], list(FRONT))
        self.assertEqual(self.sim.status()["gpioLevels"], [1, 1, 0, 0, 0, 0])

    def test_stale_does_not_unlock_legacy_immediate_off(self):
        self.send(0, FRONT)
        self.send(1)
        with self.sim._lock:
            self.sim._gate.received -= 3000
        self.assertEqual(self.sim.status()["link"], "stale")
        with self.assertRaises(ConnectionError):
            send_counts(EMPTY, "127.0.0.1", self.sim.tcp_port)
        fresh = self.send(2)
        self.assertEqual(fresh["lamp_states"], "110000")
        self.assertEqual(json.loads(fresh["decision"])["remaining"][0], 2)

    def test_mode_race_invalidates_old_packet(self):
        state = self.sim.status()
        self.sim._control("/mode/manual", "")
        self.sim._control("/control", "lamp=1&cmd=on")
        self.sim._control("/mode/auto", "")
        packet = Frame(state["epoch"], state["seq"] + 1, state["uptimeMs"], EMPTY, DARK)
        with self.assertRaises(ConnectionError):
            transmit(packet, "127.0.0.1", self.sim.tcp_port, 1)
        self.assertEqual(self.send(0)["lamp_states"], "100000")
        self.sim._control("/mode/manual", "")
        self.assertEqual(self.send(1, FRONT)["lamp_states"], "100000")
        self.sim._control("/mode/auto", "")
        self.assertEqual(self.send(2, FRONT)["lamp_states"], "110000")

    def test_drop_and_disconnect_require_fresh_evidence(self):
        self.send(0, FRONT)
        self.send(1)
        for i, fault in enumerate(["drop_ack", "disconnect", "timeout"]):
            t = 2 + i * 2
            self.sim.inject_fault(fault, delay=0.04)
            err = self.send(t)
            self.assertEqual(err["error_type"], "communication")
            self.assertEqual(err["ack"], 0)
            fresh = self.send(t + 1)
            self.assertEqual(fresh["lamp_states"], "110000")
            self.assertEqual(json.loads(fresh["decision"])["remaining"][0], 2)
        self.assertEqual(self.send(8)["lamp_states"], "110000")
        self.assertEqual(self.send(9)["lamp_states"], DARK)

    def test_late_result_cannot_be_sent(self):
        self.send(0, FRONT)
        old = self.sim.status()["seq"]
        err = self.controller.apply_at(EMPTY, 1, perf_counter() - 3)
        self.assertEqual(err["error_type"], "preflight")
        self.assertEqual(self.sim.status()["seq"], old)
        self.assertEqual(self.send(2)["lamp_states"], "110000")


class MetricTests(unittest.TestCase):
    def test_reference(self):
        for hz in (2, 4, 8):
            for name, wrong, extra in [("immediate", 5, 0), ("delay-5", 0, 5), ("delay-60", 0, 15)]:
                m, _ = evaluate(SCENES[0].samples(hz), POLICIES[name])
                self.assertEqual(
                    (
                        m["duration_s"],
                        m["false_off_zone_s"],
                        m["empty_on_zone_s"],
                        m["invalid_s"],
                        m["invalid_changes"],
                    ),
                    (40, wrong, extra, 2, 0),
                )

    def test_simultaneous_miss(self):
        m, _ = evaluate(
            [(0, (1, 1, 0), (1, 1, 0), 1), (1, (1, 1, 0), EMPTY, 1), (2, (1, 1, 0), None, 1)],
            POLICIES["immediate"],
        )
        self.assertEqual(
            (m["false_off_events"], m["false_off_zone_s"], m["any_false_off_s"]), (2, 4, 2)
        )

    def test_delayed_first_entry_is_separate(self):
        m, _ = evaluate([(0, FRONT, EMPTY, 1), (1, FRONT, FRONT, 1)], Settings())
        self.assertEqual((m["false_off_events"], m["entry_dark_zone_s"]), (0, 1))

    def test_long_occlusion_exposes_remaining_risk(self):
        scene = next(s for s in SCENES if s.name == "超长遮挡")
        quick, _ = evaluate(scene.samples(4), Settings())
        long, _ = evaluate(scene.samples(4), POLICIES["delay-120"])
        self.assertEqual((quick["false_off_events"], quick["false_off_zone_s"]), (2, 90))
        self.assertLess(rank(long), rank(quick))
