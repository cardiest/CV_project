"""Invariants for the density-constrained selector. No videos or GPU required."""

import math
import unittest

import numpy as np

from scripts import frame_selection as sp


def pair_stats(motion):
    return 0.9, 1.0, motion, 1.0, 100


class DensitySelectionTest(unittest.TestCase):
    def test_motion_allocation_and_saturation(self):
        # Three complete windows. Only the middle one moves.
        pairs = [pair_stats(40 if 6 <= i < 11 else 0) for i in range(17)]
        self.assertEqual(sp.density_quotas(pairs, 9).tolist(), [2, 5, 2])
        self.assertEqual(sp.density_quotas(pairs, 12).tolist(), [3, 6, 3])
        # Motion straddling a boundary is split equally.
        crossing = [pair_stats(40 if i == 5 else 0) for i in range(11)]
        self.assertEqual(sp.density_quotas(crossing, 6).tolist(), [3, 3])

    def test_redistribute_twice_then_fill_zero_motion_slots(self):
        extra = sp.allocate_motion(np.array([100, 5, 0, 0]), np.array([1, 2, 3, 3]), 5)
        np.testing.assert_allclose(extra, [1, 2, 1, 1])

    def test_continuous_prefixes_stay_within_rounding_error(self):
        motion = [2, 10, 23, 0, 18, 3, 50, 0, 6, 2, 10, 18, 1]
        n, count = len(motion) + 1, 8
        features = {
            (i, j): pair_stats(motion[i]) for i in range(n) for j in range(i + 1, min(n, i + 4))
        }
        adjacent = [features[i, i + 1] for i in range(n - 1)]
        bounds = sp.density_bounds(adjacent, count, continuous=True)
        ids = sp.path(np.arange(n), features, count, bounds=bounds)
        weights = sp.motion_weights(adjacent)
        mass = 1 / 3 + sp.allocate_motion(weights, np.full(n, 2 / 3), count - n / 3)
        self.assertAlmostEqual(mass.sum(), count)
        self.assertTrue(np.all((mass >= 1 / 3) & (mass <= 1)))
        chosen = np.bincount(ids, minlength=n).cumsum()
        self.assertTrue(np.all(abs(chosen - mass.cumsum()) < 1))

    def test_minimum_tail_full_pool_and_sliding_coverage(self):
        rng = np.random.default_rng(42)
        for n in (2, 3, 5, 6, 7, 10, 11, 12, 13, 73, 94, 239, 240):
            q = rng.random(n)
            features = {
                (i, j): pair_stats(rng.uniform(0, 100))
                for i in range(n)
                for j in range(i + 1, min(n, i + 4))
            }
            adjacent = [features[i, i + 1] for i in range(n - 1)]
            for k in {max(2, math.ceil(n / 3)), min(80, n), min(80, max(2, n // 2))}:
                with self.subTest(n=n, k=k):
                    quotas = sp.density_quotas(adjacent, k)
                    for continuous in (False, True):
                        bounds = sp.density_bounds(adjacent, k, continuous)
                        ids = sp.path(q, features, k, np.linspace(0, 1, n), bounds)
                        self.assertEqual(len(ids), k)
                        self.assertEqual(ids, sorted(set(ids)))
                        self.assertLessEqual(max(np.diff([-1, *ids, n])), 3)
                        if not continuous:
                            np.testing.assert_array_equal(np.bincount(np.array(ids) // 6), quotas)

    def test_static_textured_video_raises_low_budget(self):
        frame = np.random.default_rng(42).integers(0, 256, (320, 320), dtype=np.uint8)
        ids, reason = sp.adaptive_frames([frame] * 19)
        self.assertIsNone(reason)
        self.assertEqual(len(ids), 7)
        self.assertLessEqual(max(np.diff([-1, *ids, 19])), 3)

    def test_weak_tracking_and_infeasible_floor(self):
        blank = np.zeros((320, 320), dtype=np.uint8)
        ids, reason = sp.adaptive_frames([blank] * 19)
        self.assertEqual(reason, "weak_tracking")
        self.assertEqual(len(ids), 7)
        self.assertLessEqual(max(np.diff([-1, *ids, 19])), 3)
        for n, k in ((241, None), (19, 5)):
            ids, reason = sp.adaptive_frames([blank] * n, count=k)
            self.assertEqual(reason, "density_infeasible")
            self.assertEqual(len(ids), k or 80)
            self.assertEqual((ids[0], ids[-1]), (0, n - 1))
        with self.assertRaises(ValueError):
            sp.adaptive_frames([blank])
        with self.assertRaises(ValueError):
            sp.adaptive_frames([blank] * 90, count=81)

    def test_worker_limit_is_a_cap_not_a_target(self):
        blank = np.zeros((320, 320), dtype=np.uint8)
        ids, reason = sp.adaptive_frames([blank] * 19, policy="floor", limit=16)
        self.assertEqual((len(ids), reason), (7, "weak_tracking"))
        ids, reason = sp.adaptive_frames([blank] * 19, policy="floor", limit=5)
        self.assertEqual((len(ids), reason), (5, "density_infeasible"))
        self.assertEqual((ids[0], ids[-1]), (0, 18))
        for limit in (1, 81):
            with self.assertRaises(ValueError):
                sp.adaptive_frames([blank] * 19, policy="floor", limit=limit)


if __name__ == "__main__":
    unittest.main()
