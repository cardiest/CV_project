"""Compare two --keep benchmark runs on unselected frames of the 6 fps grid."""

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import imageio_ffmpeg
import numpy as np
from plyfile import PlyData

import quality_pilot as q


def references(video, selection, folder):
    from run_infer import process_image

    train = selection["indices"]
    tests = sorted(set(range(train[0], train[-1])) - set(train))
    if not tests:
        raise ValueError("No unselected intermediate frames")
    keep = "+".join(f"eq(n,{i})" for i in tests)
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                    "-f", "mov", "-i", video, "-map", "0:v:0", "-an", "-sn", "-dn",
                    "-vf", f"fps={selection['fps']},select='{keep}'", "-fps_mode", "passthrough",
                    "-frames:v", str(len(tests)), "-q:v", "2", folder / "%05d.jpg"], check=True)
    photos = [process_image(str(folder / f"{i+1:05d}.jpg")) for i in range(len(tests))]
    return tests, np.stack([((p.permute(1, 2, 0).numpy() + 1) * 127.5).round() / 255 for p in photos])


def scores(path, cameras, photos, scratch):
    result = {}
    for name, budget in q.BUDGETS.items():
        ply = scratch / (name + ".ply")
        subprocess.run(["node", q.CLI, "--gpu", "cpu", path / (name + ".sog"), ply],
                       check=True, stdout=subprocess.DEVNULL)
        splats = q.load_splats(ply, raw=False)
        if splats.means.shape[1] != budget:
            raise ValueError("Incorrect decoded profile size")
        values = np.asarray(q.render(splats, cameras, photos, scratch))
        if not np.isfinite(values).all():
            raise ValueError("Invalid render")
        result[name] = dict(psnr=float(values[:, 0].mean()), ssim=float(values[:, 1].mean()),
                            views=values.tolist())
        del splats
        ply.unlink()
    return result


def compare(roots, rows, scratch):
    from run_infer import torch

    paths = [root / row["id"] for root, row in zip(roots, rows)]
    if any(rows[0][key] != rows[1][key] for key in ("input_sha256", "selection")):
        raise ValueError("Different video or frame selection")
    poses = [torch.load(path / "classroom_poses.pt", map_location="cpu", weights_only=True) for path in paths]
    same_pose = all(torch.equal(poses[0][k], poses[1][k]) for k in ("extrinsic", "intrinsic"))
    counts = [PlyData.read(path / "canonical.ply", mmap="r")["vertex"].count for path in paths]
    selection = rows[0]["selection"]
    tests, photos = references(paths[0] / "input.mp4", selection, scratch)
    variants = []
    for path, pose in zip(paths, poses):
        cameras = q.interpolate(pose, np.asarray(selection["indices"]), tests, photos.shape[1])
        variants.append(scores(path, cameras, photos, scratch))
    return dict(frames=selection["count"], tests=tests, same_pose=same_pose,
                same_camera=rows[0]["camera"] == rows[1]["camera"], counts=counts,
                before=variants[0], after=variants[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    roots = [args.before.resolve(), args.after.resolve()]
    os.environ.setdefault("ANYSPLAT_DIR", str(q.ROOT / "tools/AnySplat"))
    os.environ["FRAMES_DIR"] = str(args.before.resolve())
    os.environ.setdefault("OMP_NUM_THREADS", "8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")
    results = []
    for phase in ("burst", "cold", "warm"):
        if not all((root / (phase + ".json")).exists() for root in roots):
            continue
        jobs = [json.loads((root / (phase + ".json")).read_text(encoding="utf8"))["jobs"] for root in roots]
        for rows in zip(*jobs, strict=True):
            with TemporaryDirectory(dir=roots[1]) as folder:
                result = compare(roots, rows, Path(folder))
            results.append(dict(phase=phase, **result))
            print(phase, result["frames"], len(result["tests"]), result["same_pose"], result["counts"],
                  [(result[side][name]["psnr"], result[side][name]["ssim"])
                   for side in ("before", "after") for name in q.BUDGETS], flush=True)
            (roots[1] / "quality.json").write_text(json.dumps(results, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
