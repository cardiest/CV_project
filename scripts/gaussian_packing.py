"""Prune once, pack Lite first and reuse full adaptive merge generations for Quality."""

import json
import subprocess
import time
from zipfile import BadZipFile, ZipFile

import numpy as np
from plyfile import PlyData, PlyParseError

BUDGETS = {"lite": 250_000, "quality": 1_000_000}


def common_count(n, largest):
    """Stop before the first halving that would undershoot the larger profile."""
    while n > largest and (n + 1) // 2 >= largest:
        n = (n + 1) // 2
    return n


def check_intermediate(path, expected, opacity="opacity_linear"):
    # Keep the decimator's full-precision linear opacity, including values above 1.
    vertices = PlyData.read(path, mmap="r")["vertex"].data
    if len(vertices) != expected or opacity not in vertices.dtype.names:
        raise ValueError("Invalid intermediate PLY count or opacity format")
    if not np.isfinite(vertices[opacity]).all():
        raise ValueError("Non-finite intermediate opacity")


def encode(work, transform, source, count, name, budget):
    ply = source
    if count > budget:
        ply = work / (name + ".ply")
        transform(source, "--decimate-adaptive", str(budget), ply)
    target = work / (name + ".sog")
    transform("--gpu", "cpu", "--sog-version", "3", ply, target)
    with ZipFile(target) as archive:
        meta = json.loads(archive.read("meta.json"))
        if (
            archive.testzip()
            or not isinstance(meta, dict)
            or meta.get("version") != 3
            or meta.get("count") != min(budget, count)
        ):
            raise ValueError("Invalid SOG")
    return target, meta["count"]


def pack_profiles(work, transform, log, *, prune=None):
    """Yield verified profiles in publication order. Retry failed shared work independently."""
    start = time.perf_counter()

    def record(stage, **fields):
        row = dict(stage=stage, elapsed_s=round(time.perf_counter() - start, 3), **fields)
        log.write(("[packing] " + json.dumps(row) + "\n").encode())
        log.flush()

    original = work / "canonical.ply"
    n = PlyData.read(original, mmap="r")["vertex"].count
    if n < 1:
        raise ValueError("Empty reconstruction")
    largest = max(BUDGETS.values())
    source, count = original, n
    errors = (OSError, subprocess.SubprocessError, PlyParseError, ValueError, KeyError, BadZipFile)
    if prune is not None and n > largest:
        pruned = work / "pruned.ply"
        try:
            stats = prune(largest)
            if not isinstance(stats, dict) or stats.get("inputs") != n:
                raise ValueError("Pruning input count mismatch")
            kept = stats["kept"]
            if type(kept) is not int or not largest <= kept <= n:
                raise ValueError("Invalid pruning budget")
            check_intermediate(pruned, kept, opacity="opacity")
        except errors as exc:
            record("fallback", step="prune", error=str(exc))
        else:
            source, count = pruned, kept
            record("prune", **stats)

    checkpoint = common_count(count, largest)
    if checkpoint < count:
        common = work / "common.ply"
        try:
            transform(source, "--decimate-adaptive", str(checkpoint), common)
            check_intermediate(common, checkpoint)
        except errors as exc:
            record("fallback", step="shared", error=str(exc))
            source, count = original, n
        else:
            record("shared", inputs=count, count=checkpoint, source=source.name)
            source, count = common, checkpoint
    else:
        record("independent", inputs=count, source=source.name)

    for name, budget in BUDGETS.items():
        try:
            target, actual = encode(work, transform, source, count, name, budget)
        except errors as exc:
            if source == original:
                raise
            record("fallback", step=name, error=str(exc))
            # The CLI refuses existing outputs. Only remove this unpublished branch.
            for suffix in (".ply", ".sog"):
                (work / (name + suffix)).unlink(missing_ok=True)
            source, count = original, n
            target, actual = encode(work, transform, source, count, name, budget)
        record(name, count=actual, source=source.name)
        yield name, target, actual
        if actual == n:
            break
