"""Convert this project's raw AnySplat export and write the viewer camera."""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from plyfile import PlyData


def prepare(folder: Path):
    # Copy-on-write avoids per-property Python decoding and leaves the raw export intact.
    ply = PlyData.read(folder / "scene.ply", mmap="c")
    vertices = ply["vertex"].data
    # Undo the exporter's permutation to match the gsplat decoder's wxyz.
    for start in range(0, len(vertices), 200000):
        batch = vertices[start:start + 200000]
        if not np.isfinite(batch.view(np.float32)).all():
            raise ValueError("Non-finite Gaussian")
        alpha = np.clip(batch["opacity"], 1e-6, 1 - 1e-6)
        batch["opacity"] = np.log(alpha / (1 - alpha))
        first = batch["rot_0"].copy()
        for i in range(3):
            batch[f"rot_{i}"] = batch[f"rot_{i+1}"]
        batch["rot_3"] = first
    ply.write(folder / "canonical.ply")

    poses = torch.load(folder / "classroom_poses.pt", map_location="cpu", weights_only=True)
    transforms = poses["extrinsic"][0].float().numpy()
    index = len(transforms) // 2
    pose = transforms[index]
    fy = float(poses["intrinsic"][0, index, 1, 1])
    if not np.isfinite(pose).all() or not fy > 0:
        raise ValueError("Invalid camera")
    origin = pose[:3, 3]
    points = np.stack([vertices[name][::32] for name in "xyz"], axis=1)
    x, y, z = ((points - origin) @ pose[:3, :3]).T
    depths = z[(z > 0) & (np.maximum(abs(x), abs(y)) < z * 0.25)]
    if not len(depths):
        raise ValueError("No visible points")
    axes = np.array([-1, -1, 1])
    camera = dict(space="playcanvas-world", position=(axes * origin).tolist(),
                  target=(axes * (origin + np.median(depths) * pose[:3, 2])).tolist(),
                  fov=float(np.degrees(2 * np.arctan(0.5 / fy))))
    (folder / "camera.json").write_text(json.dumps(camera, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
