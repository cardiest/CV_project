"""One video at a time, using the existing local inference environment."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import imageio_ffmpeg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TRANSFORM = HERE / "node_modules/@playcanvas/splat-transform/bin/cli.mjs"
FRAMES = int(os.getenv("JOB_FRAMES", "31"))
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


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
    if not 1 <= seconds <= 60 or int(stream[2]) * int(stream[3]) > 4096 * 2160:
        return 422
    return None


def process(folder, report):
    video = folder / "input.mp4"
    profiles = []
    phase = "extracting"
    with TemporaryDirectory(dir=folder, prefix="scratch-") as scratch, (folder / "worker.log").open("wb") as log:
        work = Path(scratch)
        frames = work / "frames"
        frames.mkdir()
        env = dict(os.environ, FRAMES_DIR=str(frames), OMP_NUM_THREADS="8", PYTHONUTF8="1")
        if (ROOT / "tools/AnySplat").is_dir():
            env.setdefault("ANYSPLAT_DIR", str(ROOT / "tools/AnySplat"))
        if os.name == "nt":
            env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")

        def run(*args):
            subprocess.run(args, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT,
                           timeout=1200, check=True)

        try:
            report(phase)
            run(*decoder(video), "-vf", "fps=2", "-frames:v", "120", "-q:v", "2", frames / "%05d.jpg")
            if len(list(frames.glob("*.jpg"))) < 2:
                return report("failed", error="INSUFFICIENT_FRAMES")

            phase = "reconstructing"
            report(phase)
            run(sys.executable, "-u", ROOT / "scripts/run_infer.py", "--frames", str(FRAMES),
                "--out", work / "scene.ply")

            phase = "packing"
            report(phase)
            run(sys.executable, HERE / "prepare.py", work)
            camera = json.loads((work / "camera.json").read_text(encoding="utf8"))
            cli = ["node", TRANSFORM]
            for name, budget in (("lite", 250000), ("quality", 1000000)):
                # Multi-block adaptive decimation requires WebGPU. The subsequent
                # SOG encode can run on the CPU and release the GPU sooner.
                run(*cli, "canonical.ply", "--decimate-adaptive", str(budget), name + ".ply")
                target = work / (name + ".sog")
                run(*cli, "--gpu", "cpu", "--sog-version", "3", name + ".ply", target)
                with ZipFile(target) as archive:
                    meta = json.loads(archive.read("meta.json"))
                    if archive.testzip() or meta["version"] != 3 or not 0 < meta["count"] <= budget:
                        raise ValueError("Invalid SOG")
                if profiles and profiles[0]["count"] >= meta["count"]:
                    break
                url = f"/api/v1/jobs/{folder.name}/assets/{target.name}"
                with target.open("rb") as model:
                    digest = hashlib.file_digest(model, "sha256").hexdigest()
                profile = dict(id=name, url=url, count=meta["count"], bytes=target.stat().st_size,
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
