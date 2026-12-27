"""Replay single requests and a burst through an isolated FastAPI application."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(client, root, videos, phase, keep):
    jobs = []
    start = time.perf_counter()
    for video in videos:
        with video.open("rb") as upload:
            result = client.post("/api/v1/jobs", files={"video": ("video.mp4", upload)},
                                 headers={"Idempotency-Key": f"{phase}-{len(jobs)}"})
        result.raise_for_status()
        job = result.json()["job_id"]
        jobs.append(dict(id=job, submitted_s=round(time.perf_counter() - start, 3)))
        print(phase, "submitted", job, flush=True)
    while any("ready_s" not in row for row in jobs):
        if time.perf_counter() - start > 3600:
            raise TimeoutError(phase)
        for row in jobs:
            if "ready_s" in row:
                continue
            job = row["id"]
            folder = root / job
            if keep:
                for scratch in folder.glob("scratch-*"):
                    for name in ("canonical.ply", "classroom_poses.pt", "pruned.ply"):
                        link = folder / name
                        if not link.exists() and (scratch / name).is_file():
                            link.hardlink_to(scratch / name)
            response = client.get("/api/v1/jobs/" + job)
            response.raise_for_status()
            status = response.json()
            now = round(time.perf_counter() - start, 3)
            if status["state"] == "failed" or "warning" in status:
                raise RuntimeError(status)
            if status.get("manifest_revision") and "lite_s" not in row:
                row["lite_s"] = now
            if status["state"] == "ready":
                row.update(ready_s=now, latency_s=status["elapsed_ms"] / 1000)
                print(phase, row, flush=True)
        time.sleep(0.15)
    total = max(row["ready_s"] for row in jobs)
    for row in jobs:
        folder = root / row["id"]
        row["input_sha256"] = digest(folder / "input.mp4")
        raw = (folder / "worker.log").read_text(encoding="utf8", errors="replace").splitlines()
        row["selection"] = json.loads(next(s[12:] for s in raw if s.startswith("[selection] ")))
        row["packing"] = [json.loads(s[10:]) for s in raw if s.startswith("[packing] ")]
        for name in ("canonical.ply", "pruned.ply"):
            if (folder / name).exists():
                row[name] = digest(folder / name)
        manifest = client.get("/api/v1/jobs/" + row["id"] + "/manifest.json").json()
        row["camera"] = manifest["camera"]
        row["profiles"] = {}
        for profile in manifest["profiles"]:
            path = folder / (profile["id"] + ".sog")
            if digest(path) != profile["sha256"]:
                raise ValueError("Published asset digest mismatch")
            with ZipFile(path) as archive:
                payload = {n: hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()}
            row["profiles"][profile["id"]] = dict(count=profile["count"], payload=payload)
    report = dict(total_s=total, jobs_per_minute=round(len(jobs)*60/total, 4), jobs=jobs)
    (root / (phase + ".json")).write_text(json.dumps(report, indent=2), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("videos", type=Path, nargs="+")
    parser.add_argument("--single", type=Path, help="Run this video twice before the burst")
    parser.add_argument("--keep", action="store_true", help="Hardlink temporary PLYs and poses for comparisons")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    os.environ["JOBS_DIR"] = str(root)
    from server.app import app

    with TestClient(app) as client:
        client.get("/api/v1/session").raise_for_status()
        if args.single:
            for phase in ("cold", "warm"):
                run(client, root, [args.single], phase, args.keep)
        run(client, root, args.videos, "burst", args.keep)


if __name__ == "__main__":
    main()
