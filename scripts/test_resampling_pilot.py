"""Small CPU checks for the offline thinning experiment."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from plyfile import PlyData, PlyElement

from scripts.resampling_pilot import inclusion_probabilities, resample, systematic_mask


class ResamplingTest(unittest.TestCase):
    def test_budget_bounds_and_per_row_expectation(self):
        alpha = np.array([0.08, 0.35, 0.6, 0.005, 0.2])
        for weight in (1.0, np.array([2, 3, 1, 2, 1])):
            p = inclusion_probabilities(alpha, weight, 3)
            self.assertTrue(np.all((alpha <= p) & (p <= 1)))
            self.assertAlmostEqual(p.sum(), 3, places=6)
            masks = np.stack([systematic_mask(p, (i + 0.5) / 1000) for i in range(1000)])
            self.assertTrue(np.all(masks.sum(axis=1) == 3))
            np.testing.assert_allclose(masks.mean(axis=0) * alpha / p, alpha, atol=0.001)

    def test_rejects_insufficient_budget_and_nonfinite_scores(self):
        with self.assertRaises(ValueError):
            inclusion_probabilities([0.7, 0.8], 1.0, 1)
        with self.assertRaises(ValueError):
            inclusion_probabilities([0.1, 0.2], [1, np.nan], 1)

    def test_ply_order_and_compensation(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp)
            v = np.zeros(100, dtype=[("x", "f4"), ("opacity", "f4")])
            v["x"] = np.arange(len(v))
            v["opacity"] = np.log(0.1 / 0.9)
            PlyData([PlyElement.describe(v, "vertex")]).write(source / "canonical.ply")
            result = source / "sampled.ply"
            resample(source, result, 25, False, 42)
            rows = PlyData.read(result, mmap=False)["vertex"].data
            self.assertEqual(len(rows), 25)
            self.assertTrue(np.all(np.diff(rows["x"]) > 0))
            np.testing.assert_allclose(1 / (1 + np.exp(-rows["opacity"])), 0.4, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
