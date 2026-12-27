"""Bounded CPU stages around one GPU shared by AnySplat, pruning and WebGPU."""
import hashlib
import json
import os
import re
import subprocess
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Condition, Lock

import cv2
import imageio_ffmpeg
import numpy as np

from scripts.frame_selection import CANDIDATE_FILTER, FPS, MAX_VIEWS, SIZE, adaptive_frames
from scripts.gaussian_packing import pack_profiles
from .inference import ResidentModel
from .prepare import export_canonical

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TRANSFORM = HERE / "node_modules/@playcanvas/splat-transform/bin/cli.mjs"
MAX_SECONDS = 60
FRAME_LIMIT = min(MAX_VIEWS, max(2, int(os.getenv("JOB_FRAMES", str(MAX_VIEWS)))))
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
cv2.setNumThreads(4)  # Process-wide setting. Never change it during another extraction.


class JobPool:
    """Register FIFO order before dispatch so faster clips cannot jump the queue."""

    def __init__(self):
        self.workers = ThreadPoolExecutor(max_workers=3, thread_name_prefix="reconstruction")
        self.extract = BoundedSemaphore(2)
        self.gpu = Lock()
        self.model = ResidentModel()
        self.changed = Condition()
        self.inference = deque()
        self.packing = deque()

    def submit(self, callback, job):
        with self.changed:
            self.inference.append(job)
            self.packing.append(job)
        return self.workers.submit(self._run, callback, job)

    def _run(self, callback, job):
        try:
            callback(job, self)
        finally:
            # A failure before a stage must also unblock the following jobs.
            with self.changed:
                for queue in (self.inference, self.packing):
                    if job in queue:
                        queue.remove(job)
                self.changed.notify_all()

    @contextmanager
    def turn(self, queue, job):
        with self.changed:
            self.changed.wait_for(lambda: queue[0] == job)
        try:
            yield
        finally:
            with self.changed:
                queue.popleft()
                self.changed.notify_all()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.workers.shutdown(wait=True)
        self.model.close()


def decoder(video):
    return [FFMPEG, "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
            "-f", "mov", "-i", video, "-map", "0:v:0", "-an", "-sn", "-dn"]


def validate(video):
    """Check the first decoded video stream before acknowledging the upload."""
    try:
        result = subprocess.run([*decoder(video), "-frames:v", "1", "-f", "null", "-"],
                                stderr=subprocess.PIPE, timeout=25)
    except subprocess.TimeoutExpired:
        return 422
    meta = result.stderr.decode(errors="replace").split("Stream mapping:")[0]
    stream = re.search(r"Stream #0:.*?Video: (\w+),?[^\n]*? (\d+)x(\d+)[, ]", meta)
    if not stream or stream[1] not in ("h264", "hevc"):
        return 415
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", meta)
    if result.returncode or not duration:
        return 422
    seconds = int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])
    if not 1 <= seconds <= MAX_SECONDS or int(stream[2]) * int(stream[3]) > 4096 * 2160:
        return 422
    return None


def extract_frames(video, frames, log, *, limit=FRAME_LIMIT):
    """Score the full timeline, then export only the selected views at source resolution."""
    frames.mkdir()
    raw = subprocess.run(
        [*decoder(video), "-vf", CANDIDATE_FILTER, "-frames:v", str(MAX_SECONDS * FPS),
         "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE, stderr=log, timeout=1200, check=True,
    ).stdout
    images = np.frombuffer(raw, dtype=np.uint8).reshape(-1, SIZE, SIZE)
    if len(images) < 2:
        return 0

    cv2.setRNGSeed(42)
    ids, reason = adaptive_frames(images, policy="floor", limit=limit)
    selection = dict(policy="K5b+F", fps=FPS, candidates=len(images), limit=limit,
                     count=len(ids), indices=ids, fallback=reason)
    log.write(("[selection] " + json.dumps(selection) + "\n").encode())
    log.flush()

    # Both passes use the same fps grid. Passthrough prevents FFmpeg from filling
    # skipped timestamps with duplicate JPEGs when the selected gaps vary.
    keep = "+".join(f"eq(n,{i})" for i in ids)
    subprocess.run(
        [*decoder(video), "-vf", f"fps={FPS},select='{keep}'", "-fps_mode", "passthrough",
         "-frames:v", str(len(ids)), "-q:v", "2", frames / "%05d.jpg"],
        stdout=log, stderr=subprocess.STDOUT, timeout=1200, check=True,
    )
    if len(list(frames.glob("*.jpg"))) != len(ids):
        raise ValueError("Incomplete adaptive frame extraction")
    return len(ids)


def process(folder, report, pool):
    video = folder / "input.mp4"
    profiles = []
    phase = "extracting"
    with TemporaryDirectory(dir=folder, prefix="scratch-") as scratch, (folder / "worker.log").open("wb") as log:
        work = Path(scratch)
        frames = work / "frames"

        @contextmanager
        def timed(stage):
            start = time.time()
            try:
                yield
            finally:
                row = dict(stage=stage, start=start, end=time.time())
                log.write(("[timing] " + json.dumps(row) + "\n").encode())
                log.flush()

        def gpu_call(minimum=None):
            log.flush()
            try:
                return pool.model.call(work, minimum)
            finally:
                # The resident process appends its diagnostics while this handle is idle.
                log.seek(0, os.SEEK_END)

        try:
            with pool.extract, timed("extract"):
                report(phase)
                if extract_frames(video, frames, log) < 2:
                    return report("failed", error="INSUFFICIENT_FRAMES")

            with pool.turn(pool.inference, folder.name), pool.gpu, timed("reconstruct"):
                phase = "reconstructing"
                report(phase)
                pose, fy = gpu_call()

            phase = "packing"
            report(phase)
            with timed("export"):
                camera = export_canonical(work, pose, fy)

            def prune(minimum):
                with pool.gpu, timed("prune"):
                    try:
                        return gpu_call(minimum)
                    except RuntimeError as exc:
                        # pack_profiles can recover from a failed pruner using canonical.ply.
                        raise ValueError(str(exc)) from exc

            def transform(*args):
                cpu = args[:2] == ("--gpu", "cpu")
                with nullcontext() if cpu else pool.gpu, timed("encode" if cpu else "merge"):
                    subprocess.run(("node", TRANSFORM, *args), cwd=work, stdout=log,
                                   stderr=subprocess.STDOUT, timeout=1200, check=True)

            with pool.turn(pool.packing, folder.name):
                for name, target, count in pack_profiles(work, transform, log, prune=prune):
                    url = f"/api/v1/jobs/{folder.name}/assets/{target.name}"
                    with target.open("rb") as model:
                        digest = hashlib.file_digest(model, "sha256").hexdigest()
                    profile = dict(id=name, url=url, count=count, bytes=target.stat().st_size,
                                   sha256=digest)
                    target.replace(folder / target.name)
                    profiles.append(profile)
                    report("packing" if name == "lite" else "ready", profiles=profiles, camera=camera)
                if len(profiles) == 1:
                    report("ready")
        except Exception:
            import traceback
            log.write(traceback.format_exc().encode())
            log.flush()
            if (folder / "lite.sog").exists() and profiles:
                return report("ready", warning="QUALITY_FAILED")
            code = dict(extracting="DECODE_FAILED", reconstructing="INFERENCE_FAILED",
                        packing="PACK_FAILED")[phase]
            if b"out of memory" in (folder / "worker.log").read_bytes()[-6000:].lower():
                code = "GPU_OOM"
            report("failed", error=code)
