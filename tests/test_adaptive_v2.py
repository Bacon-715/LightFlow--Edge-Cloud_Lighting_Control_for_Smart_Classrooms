import random
import unittest

from control import Lighting, Settings
from experiments.compare import evaluate
from experiments.delay_study import CONFIGS, randomized
from experiments.scenarios import SCENES

EMPTY = (0, 0, 0)
FRONT = (1, 0, 0)


class AdaptiveTests(unittest.TestCase):
    def engine(self, base=60):
        return Lighting(Settings("adaptive-v2", (base,) * 3))

    def test_first_zero_uses_elapsed_seconds_not_sample_count(self):
        for hz in (2, 4, 8):
            engine = self.engine()
            for i in range(hz * 10):
                engine.step(i / hz, FRONT)
            self.assertEqual(engine.step(10, EMPTY).remaining[0], 70)
            self.assertEqual(engine.step(11, EMPTY).remaining[0], 69)

    def test_recent_recovery_decays_and_deadline_does_not_move(self):
        engine = self.engine(10)
        for t in range(6):
            engine.step(t, EMPTY if t in (2, 3) else FRONT)
        # Two seconds visible + a 2 s recovered gap with 80% of its weight left.
        self.assertEqual(engine.step(6, EMPTY).remaining[0], 15.2)
        for t in range(7, 22):
            self.assertEqual(engine.step(t, EMPTY).mask, "110000")
        self.assertEqual(engine.step(21.2, EMPTY).mask, "000000")

    def test_recovery_memory_expires(self):
        engine = self.engine(10)
        for t in range(12):
            engine.step(t, EMPTY if t == 1 else FRONT)
        self.assertEqual(engine.step(12, EMPTY).remaining[0], 15)

    def test_invalid_manual_gap_clear_previous_history(self):
        engine = self.engine()
        engine.step(0, FRONT)
        engine.step(1, EMPTY)
        engine.step(2, FRONT)
        engine.step(3, None)
        self.assertEqual(engine.step(4, EMPTY).remaining[0], 60)
        engine.step(5, FRONT, manual=True, actual="010000")
        self.assertEqual(engine.step(6, EMPTY).remaining[0], 60)
        self.assertEqual(engine.step(8, EMPTY).remaining[0], 60)
        self.assertEqual(engine.mask, "010000")

    def test_floor_ceiling_and_zones(self):
        engine = Lighting(Settings("adaptive-v2", (2, 4, 6)))
        for t in range(10):
            engine.step(t, (1, 1, 1))
        self.assertEqual(engine.step(10, EMPTY).remaining, (3, 6, 9))
        engine = self.engine(590)
        for t in range(60):
            engine.step(t, FRONT)
        self.assertEqual(engine.step(60, EMPTY).remaining[0], 600)

    def test_superset_of_fixed_output_over_repeated_misses(self):
        for seed in range(31):
            rng = random.Random(seed)
            old = Lighting(Settings(delays=(2, 3, 5)))
            new = Lighting(Settings("adaptive-v2", (2, 3, 5)))
            for i in range(150):
                c = (
                    None
                    if rng.random() < 0.04
                    else tuple(int(rng.random() < 0.08) for _ in range(3))
                )
                d = old.step(i / 2, c)
                e = new.step(i / 2, c)
                self.assertTrue(all(x <= y for x, y in zip(d.mask, e.mask)))

    def test_fixed_inputs_independent_of_frequency(self):
        self.assertEqual(
            [s[1:3] for s in randomized(13011, 2)], [s[1:3] for s in randomized(13011, 8)][::4]
        )

    def test_complete_occlusion_can_still_fail(self):
        scene = next(s for s in SCENES if s.name == "超长遮挡")
        for hz in (2, 4, 8):
            metrics, _ = evaluate(scene.samples(hz), CONFIGS["v2-60"])
            self.assertEqual((metrics["false_off_events"], metrics["false_off_zone_s"]), (2, 70))
