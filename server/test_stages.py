"""Scheduling invariants, worker recovery and PLY compatibility without a GPU."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from . import pipeline
from .inference import ResidentModel, stage_attributes
from .prepare import export_canonical, prepare


class StageTest(unittest.TestCase):
    def test_fifo_with_early_failure_and_overlapping_phases(self):
        extracted = Event()
        exporting = Event()
        inferred = Event()
        order = []

        def work(job, pool):
            if job == "bad":
                if not extracted.wait(5):
                    raise TimeoutError()
                return
            if job == "second":
                extracted.set()
            with pool.turn(pool.inference, job), pool.gpu:
                order.append(("infer", job))
                if job == "second":
                    self.assertTrue(exporting.wait(5))
                    inferred.set()
            if job == "first":
                exporting.set()
                self.assertTrue(inferred.wait(5))
            with pool.turn(pool.packing, job):
                order.append(("pack", job))

        with pipeline.JobPool() as pool:
            tasks = [pool.submit(work, j) for j in ("bad", "first", "second")]
            for task in tasks:
                task.result(timeout=10)
        self.assertEqual(order, [("infer", "first"), ("infer", "second"),
                                 ("pack", "first"), ("pack", "second")])

    def test_timeout_and_failed_worker_are_discarded(self):
        worker = ResidentModel()
        for error in ("timed out", "out of memory"):
            child = worker.child = Mock()
            worker.pipe = Mock()
            worker.pipe.poll.return_value = error != "timed out"
            worker.pipe.recv.return_value = (False, "CUDA out of memory")
            with self.assertRaisesRegex(RuntimeError, error):
                worker.call(Path("unused"), timeout=0)
            child.kill.assert_called_once()
            child.join.assert_called_once()
            self.assertIsNone(worker.child)

    def test_fused_export_matches_original_across_chunk_boundary(self):
        checkout = Path(os.environ.get("ANYSPLAT_DIR", pipeline.ROOT / "tools/AnySplat"))
        path = checkout / "src/model/ply_export.py"
        if not path.is_file():
            self.skipTest("Requires local AnySplat checkout")
        import torch

        spec = importlib.util.spec_from_file_location("reference_exporter", path)
        legacy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(legacy)
        rng = np.random.default_rng(42)
        n = 200_003

        def sample(*shape):
            return torch.from_numpy(rng.random((1, n, *shape), dtype=np.float32))

        data = SimpleNamespace(means=sample(3), scales=sample(3), rotations=sample(4) - 0.5,
                               harmonics=sample(3, 4), opacities=sample())
        data.means[..., 2] += 1
        data.opacities[0, :2] = torch.tensor([0, 1])
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            legacy.export_ply(data.means[0], data.scales[0], data.rotations[0],
                              data.harmonics[0], data.opacities[0], work / "scene.ply")
            torch.save(dict(extrinsic=torch.eye(4)[None, None], intrinsic=torch.eye(3)[None, None]),
                       work / "classroom_poses.pt")
            prepare(work)
            expected = (work / "canonical.ply").read_bytes()
            camera = json.loads((work / "camera.json").read_text())
            stage_attributes(work, data)
            actual = export_canonical(work, np.eye(4, dtype=np.float32), 1.0)
            self.assertEqual(camera, actual)
            self.assertTrue(expected == (work / "canonical.ply").read_bytes())
            self.assertFalse((work / "attributes.npz").exists())


if __name__ == "__main__":
    unittest.main()
