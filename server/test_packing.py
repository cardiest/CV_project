"""Test shared decimation, validation and incremental publication without a GPU."""

import io
import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from plyfile import PlyData, PlyElement

from scripts import gaussian_packing as packing
from . import pipeline


def write_ply(path, count, opacity="opacity_linear"):
    vertices = np.zeros(count, dtype=[("x", "f4"), (opacity, "f4")])
    PlyData([PlyElement.describe(vertices, "vertex")]).write(path)


class PackingTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.log = io.BytesIO()
        self.merges = []
        self.encodes = []
        budgets = patch.object(packing, "BUDGETS", {"lite": 3, "quality": 10})
        budgets.start()
        self.addCleanup(budgets.stop)

    def transform(self, *args):
        if args[0] == "--gpu":
            source, target = args[-2:]
            self.encodes.append(source.name)
            n = PlyData.read(source)["vertex"].count
            with ZipFile(target, "x") as archive:
                archive.writestr("meta.json", json.dumps(dict(version=3, count=n)))
        else:
            source, action, count, target = args
            self.assertEqual(action, "--decimate-adaptive")
            self.merges.append((source.name, int(count)))
            write_ply(target, int(count))

    def generate(self, n, transform=None, *, prune=None):
        write_ply(self.work / "canonical.ply", n, "opacity")
        return packing.pack_profiles(self.work, transform or self.transform, self.log, prune=prune)

    def test_prune_once_then_share_using_actual_count(self):
        calls = []

        def prune(minimum):
            calls.append(minimum)
            write_ply(self.work / "pruned.ply", 40, "opacity")
            return dict(inputs=57, kept=40, protected=5)

        self.assertEqual([n for _, _, n in self.generate(57, prune=prune)], [3, 10])
        self.assertEqual(calls, [10])
        self.assertEqual(self.merges, [("pruned.ply", 10), ("common.ply", 3)])
        self.assertEqual(self.encodes, ["lite.ply", "common.ply"])
        self.assertEqual(PlyData.read(self.work / "canonical.ply")["vertex"].count, 57)
        self.assertIn(b'"protected": 5', self.log.getvalue())

    def test_pruned_exact_quality_without_shared_merge(self):
        def prune(minimum):
            write_ply(self.work / "pruned.ply", minimum, "opacity")
            return dict(inputs=17, kept=minimum)

        self.assertEqual([n for _, _, n in self.generate(17, prune=prune)], [3, 10])
        self.assertEqual(self.merges, [("pruned.ply", 3)])
        self.assertEqual(self.encodes, ["lite.ply", "pruned.ply"])

    def test_skip_pruning_when_original_fits_quality(self):
        def unexpected(_):
            self.fail("No rows can be removed")

        self.assertEqual([n for _, _, n in self.generate(10, prune=unexpected)], [3, 10])
        self.assertEqual(self.encodes, ["lite.ply", "canonical.ply"])

    def test_pruner_failure_reuses_original_shared_route(self):
        def failed(_):
            write_ply(self.work / "pruned.ply", 40, "opacity")
            raise subprocess.CalledProcessError(1, "prune")

        self.assertEqual([n for _, _, n in self.generate(57, prune=failed)], [3, 10])
        self.assertEqual(self.merges[0], ("canonical.ply", 15))
        self.assertIn(b'"step": "prune"', self.log.getvalue())

    def test_wrong_pruned_count_does_not_reduce_quality(self):
        def invalid(_):
            write_ply(self.work / "pruned.ply", 9, "opacity")
            return dict(inputs=57, kept=40)

        self.assertEqual([n for _, _, n in self.generate(57, prune=invalid)], [3, 10])
        self.assertEqual(self.merges[0], ("canonical.ply", 15))
        self.assertIn(b'"step": "prune"', self.log.getvalue())

    def test_pruned_input_requires_finite_logit_opacity(self):
        path = self.work / "pruned.ply"
        write_ply(path, 40)
        with self.assertRaises(ValueError):
            packing.check_intermediate(path, 40, opacity="opacity")
        vertices = np.zeros(40, dtype=[("opacity", "f4")])
        vertices["opacity"][17] = np.nan
        PlyData([PlyElement.describe(vertices, "vertex")]).write(path)
        with self.assertRaises(ValueError):
            packing.check_intermediate(path, 40, opacity="opacity")

    def test_real_counts_and_rounding(self):
        for n, expected in [
            (250_000, 250_000),
            (1_999_998, 1_999_998),
            (1_999_999, 1_000_000),
            (2_000_000, 1_000_000),
            (5_869_650, 1_467_413),
            (7_080_361, 1_770_091),
            (12_000_001, 1_500_001),
        ]:
            self.assertEqual(packing.common_count(n, 1_000_000), expected)

    def test_lite_first_then_quality_from_same_intermediate(self):
        profiles = self.generate(57)
        self.assertEqual(next(profiles)[0], "lite")
        self.assertEqual(self.merges, [("canonical.ply", 15), ("common.ply", 3)])
        self.assertEqual(self.encodes, ["lite.ply"])
        self.assertEqual(next(profiles)[0], "quality")
        self.assertEqual(self.merges[-1], ("common.ply", 10))
        self.assertTrue((self.work / "canonical.ply").exists())

    def test_checkpoint_exactly_quality(self):
        self.assertEqual([n for _, _, n in self.generate(39)], [3, 10])
        self.assertEqual(self.merges, [("canonical.ply", 10), ("common.ply", 3)])
        self.assertEqual(self.encodes, ["lite.ply", "common.ply"])

    def test_no_shared_round(self):
        self.assertEqual([n for _, _, n in self.generate(18)], [3, 10])
        self.assertEqual(self.merges, [("canonical.ply", 3), ("canonical.ply", 10)])

    def test_small_model_keeps_all_rows(self):
        self.assertEqual([n for _, _, n in self.generate(7)], [3, 7])
        self.assertEqual(self.encodes, ["lite.ply", "canonical.ply"])

    def test_only_lite_if_it_fits(self):
        self.assertEqual([name for name, _, _ in self.generate(3)], ["lite"])
        self.assertFalse(self.merges)

    def test_wrong_intermediate_count_triggers_independent_merges(self):
        def broken(*args):
            if args[-1].name == "common.ply":
                write_ply(args[-1], 14)
            else:
                self.transform(*args)

        self.assertEqual([n for _, _, n in self.generate(57, broken)], [3, 10])
        self.assertEqual(self.merges, [("canonical.ply", 3), ("canonical.ply", 10)])
        self.assertIn(b"fallback", self.log.getvalue())

    def test_corrupt_shared_branch_retries_from_original(self):
        def broken(*args):
            if args[-1].name == "lite.sog" and len(self.merges) == 2:
                args[-1].write_bytes(b"interrupted")
            else:
                self.transform(*args)

        self.assertEqual([n for _, _, n in self.generate(57, broken)], [3, 10])
        self.assertEqual(self.merges[-2:], [("canonical.ply", 3), ("canonical.ply", 10)])

    def test_failed_quality_retry_preserves_published_lite(self):
        events = []

        def run(args, **kwargs):
            if args[0] == "node":
                self.assertEqual(pool.gpu.locked(), args[2] != "--gpu")
                if args[-1].name == "quality.ply":
                    raise subprocess.CalledProcessError(1, "decimation")
                self.transform(*args[2:])

        def gpu_call(folder, minimum):
            self.assertTrue(pool.gpu.locked())
            if minimum is None:
                write_ply(folder / "canonical.ply", 57, "opacity")
                return None, None
            self.assertEqual(minimum, 10)
            write_ply(folder / "pruned.ply", 49, "opacity")
            return dict(inputs=57, kept=49)

        with (
            pipeline.JobPool() as pool,
            patch.object(pool.model, "call", side_effect=gpu_call),
            patch.object(pipeline, "export_canonical", return_value={}),
            patch.object(pipeline, "extract_frames", return_value=47),
            patch.object(pipeline.subprocess, "run", side_effect=run),
        ):
            def process(job, p):
                pipeline.process(self.work, lambda stage, **info: events.append((stage, info)), p)

            pool.submit(process, self.work.name).result(5)
        self.assertEqual(self.merges[0], ("pruned.ply", 13))
        self.assertEqual(events[-2][0], "packing")
        self.assertEqual(events[-2][1]["profiles"][0]["id"], "lite")
        self.assertEqual(events[-1], ("ready", {"warning": "QUALITY_FAILED"}))
        self.assertTrue((self.work / "lite.sog").is_file())
        self.assertFalse((self.work / "quality.sog").exists())
        self.assertFalse(list(self.work.glob("scratch-*")))
