# Adaptive Gaussian pruning before shared compression

[Algorithm](../scripts/adaptive_pruning.py) · [Runner](../scripts/resampling_pilot.py) · [Per-view measurements](adaptive-pruning.json) · [Previous study](shared-packing.md)

## Comparison

Both methods use the same frozen AnySplat reconstruction, predicted poses and shared SplatTransform 3.13.1 compressor on this RTX 4080 Laptop. The classroom has 47 inputs and 5,869,650 Gaussians. The indoor clip has 54 inputs and 7,080,361 Gaussians. The 45 and 34 evaluation photos are disjoint from their respective input sets. The shared-only packages from the previous study provide a separate reference without pre-pruning.

The previous experimental method samples 4,194,304 rows with projected radius weighting, a systematic draw in original order and inverse-probability opacity compensation. The new method adjusts the count and uses local coverage, input gradients and projected area. Both deliver 250,000 Lite and 1,000,000 Quality Gaussians. Following this study the [worker](../server/README.md#adaptive-gaussian-pruning) adopted the new method above the Quality budget with seed 42. The paired speed comparisons below use the previous experimental method as their baseline. The earlier worker used shared merging alone.

## Results

The new method saved **6.19 seconds in the classroom and 1.38 seconds indoors** on average across seeds 42 and 43. All four combinations of clip and profile had slightly higher mean PSNR and lower edge error. Classroom SSIM fell by about 0.001. The indoor SSIM gain recovered only part of the loss relative to shared merging alone.

| Clip | Method | Before merge | Prefilter (s) | Lite (s) | Both (s) | Saving |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Classroom | Previous | 4,194,304 | 4.44 | 47.20 | 51.45 | — |
| Classroom | New | 4,000,000 | 2.86 | 43.29 | 45.26 | 12.0% |
| Indoor | Previous | 4,194,304 | 5.12 | 48.25 | 52.52 | — |
| Indoor | New | 4,194,304 | 3.00 | 46.93 | 51.14 | 2.6% |

In the classroom two complete halvings now produce the exact Quality count. That removes a separate 2.73-second merge. Indoors both methods hit the same limit and the shared stage took 36.23 → 36.97 seconds. The indoor speed gain came from the faster prefilter. The new implementation uses PyTorch on CUDA for projection, ordering and probability solving, while the previous sampler used NumPy. The times reflect the complete implementations, including that hardware difference.

| Clip and profile | PSNR (dB) | SSIM | Edge MAE | Tile P95 | Views with lower edge MAE |
| --- | ---: | ---: | ---: | ---: | ---: |
| Classroom Lite | 19.379 → 19.413 | 0.69268 → 0.69175 | 41.094 → 40.840 | 46.874 → 46.812 | 40/45 |
| Classroom Quality | 20.397 → 20.427 | 0.72885 → 0.72770 | 36.010 → 35.893 | 41.809 → 41.605 | 40/45 |
| Indoor Lite | 19.891 → 19.922 | 0.66634 → 0.66874 | 33.780 → 33.673 | 43.062 → 42.943 | 25/34 |
| Indoor Quality | 20.445 → 20.496 | 0.69831 → 0.70049 | 31.100 → 31.023 | 40.018 → 39.521 | 24/34 |

Each view counts once after averaging its two seeds. Quality PSNR improved in 40/45 classroom and 30/34 indoor views. The worst paired changes were −0.035 dB at 10.819 s and −0.137 dB at 4.820 s, respectively. At the indoor shelf at 8.822 s, Quality improved by 0.126 dB and 0.00868 SSIM. Fine grain remains visible on the shelf. The shared-only reference scored 0.72410 and 0.70731 Quality SSIM in the classroom and indoors. The new indoor result remains 0.00681 below that reference.

### What changed locally

These checks use the assigned input tiles before merging. A missing tile has positive original mass and no retained center. The relative opacity error sums the absolute per-tile changes in linear opacity, then divides by total assigned mass. Offscreen rows are excluded. These calculations precede final logit rounding.

| Clip | Occupied tiles | Missing tiles before → after, seeds 42 / 43 | Mean relative opacity error | Strong-edge rows kept, edge weight off → on |
| --- | ---: | --- | ---: | ---: |
| Classroom | 86,196 | 132 / 133 → 0 / 0 | 0.9560% → 0.00095% | 512,369 → 625,001 |
| Indoor | 86,092 | 186 / 198 → 0 / 0 | 2.5133% → 0.00250% | 577,792 → 709,704 |

For the edge control, set E to zero in the new probability computation, hold the new count fixed and score both masks on the original E ≥ 0.5 set. Means are rounded to whole splats. This checks allocation. It cannot establish how much of the decoded improvement comes from edge weighting alone. On the exact same new masks, the extra compensation reduced mean tile error from 0.773% and 1.540% to the figures above.

### Exploratory controls

With seed 42 and radius-based allocation, the initial classroom estimate of 3,963,576 left 1,981,788 rows after the common merge. The profiles then repeated similar work. Rounding to 4,000,000 reduced total time from 54.54 to 46.24 seconds. At 4,194,304 the protected radius variant took 52.35 seconds and scored 20.347 dB on Quality, below the previous 20.401 dB. Keeping the aligned budget and switching from radius to area brought classroom Quality from 20.391 to 20.430 dB. Indoors the same change at 4,194,304 brought Quality from 20.460 to 20.496 dB.

These two clips informed the choice of area weighting and budget rounding. No held-out photos enter the pruning function, but these are development results. Two paired runs give limited timing evidence. Validate on new trajectories. The next useful test is depth-aware grouping where foreground and background share an image tile, with particular attention to the indoor 4.820-second regression.

## How the budget and protection work

1. Take up to eight equally spaced reconstruction views. Apply the same shorter-side resize and 448×448 center crop as the model. For each center choose the in-frame view with maximum geometric mean focal length divided by positive depth. In that view sample a grayscale Sobel magnitude after Gaussian smoothing and one-pixel dilation. Map 0.08–0.60 linearly to an edge strength E in [0, 1].
2. Reuse the previous weight `w = min(4, sqrt(1 + r²))` for projected radius r. Compute `s = α w (1 + 0.65 E)`. Protect the largest s in each occupied 4×4 tile of the assigned view, resolving ties by original row. The probability floor L is 1 for protected rows and α for the rest. Offscreen rows use unit weight, zero edge strength and no local redistribution.
3. Estimate demand as `ceil(sum(clip(s / 0.22, L, 1)))`. The experiment uses 0.22 as the nominal compensated opacity for a unit-weight flat-region splat. Bound demand by available rows, the final profile size and the usual 2²² pre-merge ceiling. If necessary the sum of probability floors takes priority over that ceiling. Round up within 5% of a feasible full merge boundary. This gave 3,963,576 → 4,000,000 for the classroom and 4,861,869 → 4,194,304 indoors.
4. Solve `sum(clip(c s w, L, 1)) = B` by bisection. The second w approximates projected area when allocating the B slots. Draw systematically in camera, tile, pixel and original-row order with one seeded offset. Write selected rows in original order.
5. Start with `α / p` for retained probabilities p. In each tile, scale back excess compensation proportionally to each increase above original α. Distribute a deficit proportionally to spare capacity, bounded by 25% of the compensated value and the remaining room to 1. Record residuals when there is insufficient capacity. These tile sums are a proxy for coverage. They omit visibility, opacity compositing and the orientation of projected ellipses.

## Evaluation protocol

Each method runs in a fresh process. The order was indoor previous → new, classroom new → previous for seed 43, then classroom previous → new, indoor new → previous for seed 42. The two seeds share the same test photos. The comparison gives each seed equal weight. The preliminary runs used to select the weighting rule are separate from the timed pairs.

The clock starts at the canonical PLY and includes prefilter imports, projection, resampling, temporary writes, child processes, merges, SOG v3 encoding and package checks. Lite is time to the first file. Both is cumulative time through Quality. The timings exclude inference, network transfer and evaluation. Each SOG is decoded and rendered at the same interpolated poses. All metrics use floating-point images before JPEG export. PSNR is in dB. Higher PSNR and SSIM are better. Both error measures use the 0–255 scale and lower is better.

- Edge MAE averages absolute RGB errors where the held-out photograph's grayscale Sobel magnitude reaches its 90th percentile. The edge mask is independent of the rendered output.
- Tile P95 first averages absolute RGB errors within each non-overlapping 16×16 image tile, then takes the 95th percentile per view and averages across views. This measures difficult regions beyond the edge mask.

## Worker integration check

The [worker measurements](adaptive-pruning-worker.json) come from fresh uploads through the local FastAPI test client, with the actual selector, GPU inference, pruning subprocess and compressor. Each clip ran once with the final implementation. These timings are separate from the frozen paired study. Prune, Lite and Both are cumulative seconds starting at the canonical PLY. Ready is the elapsed job time reported by the API, including frame selection and inference.

| Clip | Views | Pruned count | Shared count | Prune (s) | Lite (s) | Both (s) | Ready (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom | 47 | 4,000,000 | 1,000,000 | 6.13 | 44.13 | 46.12 | 91.52 |
| Indoor | 54 | 4,194,304 | 1,048,576 | 3.34 | 42.02 | 46.13 | 101.67 |

The integration uses an explicit gradient magnitude calculation and fixed-point tile accumulation to stabilize replay. For each upload the offline sampler on the same canonical PLY, poses and ordered photos reproduced the worker's pruned PLY byte for byte. This check fixes the reconstruction, since repeating GPU inference can change individual Gaussians.

Both jobs exposed Lite at revision 1, then added Quality at revision 2 without changing the initial camera or Lite digest. Both SOGs per job matched the published sizes and digests, decoded to the expected counts and contained only finite values. The original uploads remained private and the worker removed its scratch directories.

## Reproduction

Run from the repository root with the AnySplat environment and local SplatTransform dependencies. Use a fresh output directory and the original video associated with the selected source. Repeat for both scenes and seeds. The input directory contains the canonical PLY, camera file and selected JPEGs. The runner verifies their order against the parent `inputs.json`. Evaluation checks the video and SOG digests.

```powershell
$python = './envs/anysplat/Scripts/python.exe'
$source = 'outputs/quality-vs-2fps/classroom/adaptive'
$video = (Get-ChildItem assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
$runner = 'scripts/resampling_pilot.py'
$out = 'outputs/pruning-replay'
$seed = 42
& $python $runner $source --out $out --seed $seed --projected --budget 4194304
& $python $runner $source --out $out --seed $seed --adaptive
& $python $runner $source --out $out --seed $seed --projected --budget 4194304 --evaluate $video
& $python $runner $source --out $out --seed $seed --adaptive --evaluate $video
```

Use `--adaptive-radius` to omit the second w during allocation. Supply an explicit `--budget` with either adaptive mode to override the automatic count. The classroom radius controls used 3,963,576 and 4,194,304 as overrides.
