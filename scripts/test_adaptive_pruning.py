"""CPU checks for the projection, local protection and adaptive budget."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import torch
from PIL import Image
from plyfile import PlyData, PlyElement

from scripts import adaptive_pruning as pruning


class AdaptivePruningTest(unittest.TestCase):
    def test_crop_projection_and_input_order(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "adaptive"
            folder = source / "inputs"
            folder.mkdir(parents=True)
            rgb = np.zeros((448, 600, 3), np.uint8)
            rgb[:, 300:] = 255
            Image.fromarray(rgb).save(folder / "00007.jpg")
            k = torch.eye(3)
            k[:2, 2] = 0.5
            poses = dict(extrinsic=torch.eye(4)[None, None], intrinsic=k[None, None])
            torch.save(poses, source / "classroom_poses.pt")
            ids = source.parent / "inputs.json"
            ids.write_text(json.dumps({"inputs": {"adaptive": [7]}}))
            fields = ("x", "y", "z", "scale_0", "scale_1", "scale_2")
            vertices = np.zeros(4, dtype=[(f, "f4") for f in fields])
            vertices["z"] = [1, 1, -1, 1]
            vertices["x"] = [0, 0.25, 0, 0.6]
            weight, edge, tile, _ = pruning.project(vertices, source, "cpu")
            self.assertEqual(edge.tolist(), [1, 0, 0, 0])
            self.assertEqual((tile > 0).tolist(), [True, True, False, False])
            self.assertEqual(weight.tolist(), [4, 4, 1, 1])
            ids.write_text(json.dumps({"inputs": {"adaptive": [9]}}))
            with self.assertRaises(ValueError):
                pruning.project(vertices, source, "cpu")
            # Online FFmpeg numbering is contiguous and independent of pilot manifests.
            ids.unlink()
            with self.assertRaises(ValueError):
                pruning.project(vertices, source, "cpu", folder)
            (folder / "00007.jpg").rename(folder / "00001.jpg")
            live = pruning.project(vertices, source, "cpu", folder)
            for actual, expected in zip(live, (weight, edge, tile)):
                self.assertTrue(torch.equal(actual, expected))

    def test_local_representatives_ties_and_exact_size(self):
        tile = torch.tensor([1, 2, 2, 0, 1, 1, 0, 2])
        pixel = torch.arange(len(tile))
        alpha = torch.full((8,), 0.05)
        weight, edge = torch.ones(8), torch.zeros(8)
        edge[5] = 1
        p, info = pruning.probabilities(alpha, weight, edge, tile, 1, budget=4)
        self.assertEqual(info["protected"], 2)
        self.assertEqual(p[5], 1)
        self.assertEqual(p[1], 1)
        self.assertLess(p[2], 1)
        self.assertTrue(torch.all((p >= alpha) & (p <= 1)))
        for seed in range(10):
            keep = pruning.select(p, tile, pixel, seed)
            self.assertEqual(int(keep.sum()), 4)
            self.assertTrue(keep[5] and keep[1])
            self.assertTrue(torch.equal(keep, pruning.select(p, tile, pixel, seed)))
        with self.assertRaises(ValueError):
            pruning.probabilities(alpha, weight, edge, tile, 1, budget=2)

    def test_edge_demand_and_budget_boundaries(self):
        n = 100
        alpha, weight, tile = torch.full((n,), 0.05), torch.ones(n), torch.ones(n, dtype=torch.int)
        _, plain = pruning.probabilities(alpha, weight, torch.zeros(n), tile, 1)
        _, detailed = pruning.probabilities(alpha, weight, torch.ones(n), tile, 1)
        self.assertGreater(detailed["kept"], plain["kept"])
        edge = torch.zeros(n)
        edge[1:3] = 1
        p, _ = pruning.probabilities(alpha, weight, edge, tile, 1, budget=30)
        self.assertGreater(p[2], p[3])
        count = pruning.adaptive_count
        self.assertEqual(count(39, 10, 100, 10), 40)
        self.assertEqual(count(37, 10, 100, 10), 37)
        self.assertEqual(count(39, 10, 39, 10), 39)
        self.assertEqual(count(1, 10, 100, 10), 10)
        self.assertEqual(count(5_000_000, 1_000_000, 6_000_000, 1_000_000), 1 << 22)

    def test_bounded_local_compensation_and_offscreen_fallback(self):
        alpha = torch.tensor([0.2, 0.1, 0.2, 0.24, 0.1, 0.4], dtype=torch.float64)
        tile = torch.tensor([1, 1, 2, 2, 0, 0])
        keep = torch.tensor([True, False, True, False, True, False])
        probs = torch.full_like(alpha, 0.5)
        result, errors = pruning.compensate(alpha, probs, keep, tile)
        np.testing.assert_allclose(result, [0.3, 0.44, 0.2])
        self.assertLess(errors["relative_tile_error_after"], errors["relative_tile_error_before"])
        alpha[3] = 0.9
        result, _ = pruning.compensate(alpha, probs, keep, tile)
        self.assertAlmostEqual(float(result[1]), 0.5)
        self.assertTrue(torch.all((result >= alpha[keep]) & (result <= 1)))

    def test_area_changes_priority_without_changing_demand(self):
        alpha = torch.full((12,), 0.06)
        edge, tile = torch.zeros(12), torch.zeros(12, dtype=torch.int)
        weight = torch.ones(12)
        weight[2] = 1.5
        p, info = pruning.probabilities(alpha, weight, edge, tile, 1)
        radius, control = pruning.probabilities(alpha, weight, edge, tile, 1, area=False)
        self.assertEqual(info, control)
        self.assertGreater(p[2], radius[2])
        self.assertLess(p[3], radius[3])
        alpha[2] = torch.nan
        with self.assertRaises(ValueError):
            pruning.probabilities(alpha, weight, edge, tile, 1)

    def test_tile_correction_is_independent_of_accumulation_order(self):
        generator = torch.Generator().manual_seed(42)
        alpha = torch.rand(2048, dtype=torch.float64, generator=generator) * 0.2
        tile = torch.arange(len(alpha)) % 7 + 1
        keep = torch.arange(len(alpha)) % 2 == 0
        probs = torch.full_like(alpha, 0.5)
        expected, _ = pruning.compensate(alpha, probs, keep, tile)
        order = torch.randperm(len(alpha), generator=generator)
        actual, _ = pruning.compensate(alpha[order], probs[order], keep[order], tile[order])
        self.assertTrue(torch.equal(expected, actual[order[keep[order]].argsort()]))

    @patch("torch.cuda.is_available", return_value=False)
    def test_resample_output_order_and_no_op(self, _):
        with TemporaryDirectory() as tmp:
            source = Path(tmp)
            rows = np.zeros(50, dtype=[("x", "f4"), ("opacity", "f4")])
            rows["x"] = np.arange(50)
            rows["opacity"] = np.log(0.05 / 0.95)
            PlyData([PlyElement.describe(rows, "vertex")]).write(source / "canonical.ply")
            tile = torch.arange(50) % 4 + 1
            projected = (torch.ones(50), torch.zeros(50), tile, tile)
            # A recording mock holds the memory-mapped PLY open on Windows.
            with patch.object(pruning, "project", new=lambda *_: projected):
                for minimum in (5, 50):
                    target = source / f"sampled-{minimum}.ply"
                    info = pruning.resample(source, target, None, 42, minimum)
                    actual = PlyData.read(target, mmap=False)["vertex"].data
                    self.assertEqual(len(actual), info["kept"])
                    if minimum == 50:
                        np.testing.assert_array_equal(actual, rows)
                    else:
                        self.assertTrue(minimum <= len(actual) < len(rows))
                        self.assertTrue(np.all(np.diff(actual["x"]) > 0))
                        self.assertTrue(np.isfinite(actual["opacity"]).all())
