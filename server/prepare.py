"""Convert this project's raw AnySplat export and write the viewer camera."""
import json
import sys
from pathlib import Path

import numpy as np
from plyfile import PlyData, PlyElement


def normalize(batch):
    if not np.isfinite(batch.view(np.float32)).all():
        raise ValueError("Non-finite Gaussian")
    alpha = np.clip(batch["opacity"], 1e-6, 1 - 1e-6)
    batch["opacity"] = np.log(alpha / (1 - alpha))


def export_canonical(folder, pose, fy):
    """Fuse AnySplat's DC-only PLY export and prepare() into one CPU pass."""
    from scipy.spatial.transform import Rotation

    names = ("x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2",
             "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3")
    source = folder / "attributes.npz"
    with np.load(source) as data:
        xyz = data["xyz"]
        vertices = np.zeros(len(xyz), dtype=[(name, "f4") for name in names])
        columns = vertices.view(np.float32).reshape(-1, len(names))
        columns[:, :3] = xyz
        columns[:, 6:9] = data["dc"]
        columns[:, 9] = data["opacity"]
        columns[:, 10:13] = data["scales"]
        rotations = data["rotations"]
        for start in range(0, len(vertices), 200_000):
            span = slice(start, start + 200_000)
            # Retain SciPy's normalization and sign choice. The two old
            # permutations (xyzw -> wxyz -> xyzw) cancel exactly.
            matrices = Rotation.from_quat(rotations[span]).as_matrix()
            columns[span, 13:] = Rotation.from_matrix(matrices).as_quat()
            normalize(vertices[span])
    source.unlink()
    PlyData([PlyElement.describe(vertices, "vertex")]).write(folder / "canonical.ply")
    return viewer_camera(vertices, pose, fy)


def prepare(folder: Path):
    import torch

    # Copy-on-write avoids per-property Python decoding and leaves the raw export intact.
    ply = PlyData.read(folder / "scene.ply", mmap="c")
    vertices = ply["vertex"].data
    # Undo the exporter's permutation to match the gsplat decoder's wxyz.
    for start in range(0, len(vertices), 200000):
        batch = vertices[start:start + 200000]
        normalize(batch)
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
    camera = viewer_camera(vertices, pose, fy)
    (folder / "camera.json").write_text(json.dumps(camera, allow_nan=False), encoding="utf8")


def viewer_camera(vertices, pose, fy):
    if not np.isfinite(pose).all() or not fy > 0:
        raise ValueError("Invalid camera")
    origin = pose[:3, 3]
    points = np.stack([vertices[name][::32] for name in "xyz"], axis=1)
    x, y, z = ((points - origin) @ pose[:3, :3]).T
    depths = z[(z > 0) & (np.maximum(abs(x), abs(y)) < z * 0.25)]
    if not len(depths):
        raise ValueError("No visible points")
    axes = np.array([-1, -1, 1])
    return dict(space="playcanvas-world", position=(axes * origin).tolist(),
                target=(axes * (origin + np.median(depths) * pose[:3, 2])).tolist(),
                fov=float(np.degrees(2 * np.arctan(0.5 / fy))))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
