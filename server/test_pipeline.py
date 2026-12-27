"""Exercise the worker's real two-pass FFmpeg extraction without a GPU."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from . import pipeline


class ExtractionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.video = self.folder / "input.mp4"
        self.frames = self.folder / "frames"
        self.log = self.folder / "worker.log"

    def encode(self, images):
        _, h, w = images.shape
        subprocess.run(
            [
                pipeline.FFMPEG,
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-s",
                f"{w}x{h}",
                "-r",
                "6",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "0",
                self.video,
            ],
            input=images.tobytes(),
            check=True,
            timeout=30,
        )

    def extract(self, limit=80):
        with self.log.open("wb") as log:
            count = pipeline.extract_frames(self.video, self.frames, log, limit=limit)
        record = next(
            line for line in self.log.read_bytes().splitlines() if line.startswith(b"[selection] ")
        )
        selection = json.loads(record.split(b" ", 1)[1])
        ids = selection["indices"]
        files = sorted(self.frames.glob("*.jpg"))
        self.assertEqual(len(files), count)
        self.assertEqual(len(ids), count)
        self.assertEqual(ids, sorted(set(ids)))
        self.assertLessEqual(count, limit)
        return ids, selection["fallback"], files

    def test_motion_and_source_resolution(self):
        rng = np.random.default_rng(42)
        base = cv2.GaussianBlur(rng.integers(0, 256, (320, 400), dtype=np.uint8), (5, 5), 1)
        # A pause followed by a horizontal pan.
        images = np.stack([np.roll(base, 20 * max(0, i - 17), axis=1) for i in range(36)])
        self.encode(images)
        ids, fallback, files = self.extract()
        self.assertIsNone(fallback)
        self.assertGreater(len(ids), 12)
        self.assertGreater(sum(i >= 18 for i in ids), sum(i < 18 for i in ids))
        self.assertLessEqual(max(np.diff([-1, *ids, len(images)])), 3)
        for i, file in zip(ids, files):
            jpeg = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            self.assertEqual(jpeg.shape, images[i].shape)
            self.assertLess(cv2.absdiff(jpeg, images[i]).mean(), 6)

    def test_minute_covers_both_ends_at_hard_cap(self):
        levels = np.linspace(20, 220, 360, dtype=np.uint8)
        self.encode(np.broadcast_to(levels[:, None, None], (360, 64, 96)))
        self.assertIsNone(pipeline.validate(self.video))
        ids, fallback, files = self.extract()
        self.assertEqual(fallback, "density_infeasible")
        self.assertEqual((len(ids), ids[0], ids[-1]), (80, 0, 359))
        for index in (0, -1):
            jpeg = cv2.imdecode(np.frombuffer(files[index].read_bytes(), np.uint8), 0)
            self.assertAlmostEqual(jpeg.mean(), levels[index], delta=3)

    def test_weak_tracking_and_smaller_budget(self):
        self.encode(np.full((19, 64, 96), 127, dtype=np.uint8))
        ids, fallback, _ = self.extract(limit=8)
        self.assertEqual(fallback, "weak_tracking")
        self.assertEqual(len(ids), 7)
        self.assertLessEqual(max(np.diff([-1, *ids, 19])), 3)

    def test_too_few_candidates_stop_before_inference(self):
        self.encode(np.zeros((1, 64, 96), dtype=np.uint8))
        states = []
        with pipeline.JobPool() as pool:
            pipeline.process(self.folder, lambda state, **info: states.append((state, info)), pool)
        self.assertEqual(
            states,
            [
                ("extracting", {}),
                ("failed", {"error": "INSUFFICIENT_FRAMES"}),
            ],
        )
        self.assertTrue(self.video.is_file())
        self.assertFalse(list(self.folder.glob("scratch-*")))

    def test_inference_receives_all_inputs_and_failure_keeps_upload(self):
        self.encode(np.zeros((6, 64, 96), dtype=np.uint8))
        original = self.video.read_bytes()
        states = []

        def extracted(video, frames, log):
            frames.mkdir()
            for i in range(54):
                (frames / f"{i:05d}.jpg").touch()
            return 54

        def check_inputs(work, minimum):
            self.assertIsNone(minimum)
            self.assertEqual(len(list((work / "frames").glob("*.jpg"))), 54)
            raise RuntimeError("inference")

        with pipeline.JobPool() as pool, patch.object(pipeline, "extract_frames", extracted), \
                patch.object(pool.model, "call", side_effect=check_inputs) as run:
            def report(state, **info):
                states.append((state, info))

            pool.submit(lambda job, p: pipeline.process(self.folder, report, p), self.folder.name).result(5)
        run.assert_called_once()
        self.assertEqual(states[-1], ("failed", {"error": "INFERENCE_FAILED"}))
        self.assertFalse(list(self.folder.glob("scratch-*")))
        self.assertEqual(self.video.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
