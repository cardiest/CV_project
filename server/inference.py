"""One supervised CUDA process. Only paths and small replies cross the pipe."""

import multiprocessing
import os
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def reconstruct(model, work):
    from scripts.run_infer import predict, torch

    paths = sorted((work / "frames").glob("*.jpg"))
    torch.cuda.reset_peak_memory_stats()
    gaussians, pred_pose = predict(model, paths)
    poses = {k: v.detach().cpu() if torch.is_tensor(v) else v for k, v in pred_pose.items()}
    torch.save(poses, work / "classroom_poses.pt")
    stage_attributes(work, gaussians)
    print(f"[n_gaussians] {gaussians.means.shape[1]}")
    print(f"[peak] {torch.cuda.max_memory_allocated()/1024**3:.2f} GiB")
    index = poses["extrinsic"].shape[1] // 2
    return poses["extrinsic"][0, index].float().numpy(), float(poses["intrinsic"][0, index, 1, 1])


def stage_attributes(work, gaussians):
    # Keep the original CUDA log and float32 values. Only DC is written by the
    # original exporter. Move the SciPy rotation conversion off the GPU queue.
    np.savez(work / "attributes.npz",
             xyz=gaussians.means[0].cpu().numpy(),
             dc=gaussians.harmonics[0, ..., 0].contiguous().cpu().numpy(),
             opacity=gaussians.opacities[0].cpu().numpy(),
             scales=gaussians.scales[0].log().cpu().numpy(),
             rotations=gaussians.rotations[0].cpu().numpy())


def serve(pipe):
    os.environ["OMP_NUM_THREADS"] = "8"
    if (ROOT / "tools/AnySplat").is_dir():
        os.environ.setdefault("ANYSPLAT_DIR", str(ROOT / "tools/AnySplat"))
    if os.name == "nt":
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")

    with pipe:
        try:
            start = time.perf_counter()
            from scripts.run_infer import load_model, torch

            model = load_model()
            loaded = f"model loaded in {time.perf_counter()-start:.2f}s including imports"
        except (Exception, SystemExit):
            pipe.send((False, traceback.format_exc()))
            return
        while True:
            try:
                request = pipe.recv()
            except EOFError:
                return
            if request is None:
                return
            work, minimum = request
            try:
                with (work.parent / "worker.log").open("a", encoding="utf8") as log, \
                        redirect_stdout(log), redirect_stderr(log):
                    if minimum is None:
                        print("[load]", loaded)
                        loaded = "reused resident model"
                        result = reconstruct(model, work)
                    else:
                        from scripts.adaptive_pruning import resample

                        result = resample(work, work / "pruned.ply", budget=None, seed=42,
                                          minimum=minimum, frames=work / "frames")
                    torch.cuda.empty_cache()
                pipe.send((True, result))
            except Exception:
                # Never reuse a potentially poisoned CUDA context.
                pipe.send((False, traceback.format_exc()))
                return


class ResidentModel:
    """Calls are serialized by the scheduler, including WebGPU exclusion."""

    def __init__(self):
        self.child = None

    def start(self):
        if self.child is not None:
            if self.child.is_alive():
                return
            self.close()
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        with child:
            process = ctx.Process(target=serve, args=(child,), daemon=True)
            process.start()
        self.child, self.pipe = process, parent

    def call(self, work, minimum=None, timeout=1200):
        self.start()
        try:
            self.pipe.send((work, minimum))
            if not self.pipe.poll(timeout):
                raise TimeoutError("GPU worker timed out")
            ok, result = self.pipe.recv()
            if not ok:
                raise RuntimeError(result)
            return result
        except (EOFError, OSError, RuntimeError) as exc:
            self.close(force=True)
            raise RuntimeError(f"GPU worker failed: {exc}") from exc

    def close(self, force=False):
        if self.child is None:
            return
        if not force and self.child.is_alive():
            try:
                self.pipe.send(None)
            except OSError:
                pass
            self.child.join(5)
        self.pipe.close()
        if self.child.is_alive():
            self.child.kill()
        self.child.join()
        self.child.close()
        self.child = None
