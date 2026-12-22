# SplatCam experiments on keyframe selection and Gaussian simplification

[System architecture](ARCHITECTURE.md) · [Chinese engineering notes](EXPERIMENT_DESIGN.zh-CN.md) · [Model credits](../THIRD_PARTY_NOTICES.md)

**Main experiment.** Let the video determine both the number and the timing of the selected frames within the device's measured capacity. Keep 31 views as a control for the classroom clip. Evaluate the final scene on a phone, including the time spent preparing the mobile models.

**Pilot decision.** Start the next classroom tests around 48 adaptive views. The [frame-count sweep](../results/frame-sweep.md) compares renders with 45 held-out video frames. The selector improved average fidelity at 48 views but lost to uniform selection at 31. Independent cameras and more scenes are still needed. Pruning before merging shortened one merge run and reduced average image fidelity at the final Lite budget. Keep the existing merge as the comparison baseline.

## 1. What each experiment measures

| Study | Change | Hold fixed | Primary comparison |
| --- | --- | --- | --- |
| K · Keyframes | Frame count and placement, with separate controls for each | Source clip, crop, pretrained weights, inference settings and renderer | Render each reconstruction at registered test cameras and compare with **real photographs** |
| G · Gaussians | Which Gaussians to remove or merge | One source PLY, its poses, view split, final count, encoding and renderer | Compare each decoded result with **renders of the original PLY** at the same cameras |

The pilot used a 15.61 s Redmi K70 Pro classroom clip. Study G uses the uniform K0 reconstruction with **4,071,524 Gaussians** in a 276,864,049-byte PLY. The K4 capacity probe below uses different frames. The [historical benchmark](../results/metrics.json) contains 4,062,946 Gaussians from another run. Keep these records separate.

Both studies reuse frozen AnySplat and VGGT weights. All pilot changes ran offline. This document records their settings and results. The proposed modules and experiment switches below are still pending.

## 2. K · Adaptive keyframe selection

**Hypothesis.** Spend more views on fast motion or new scene coverage. Skip redundant frames during pauses. Test whether the extra views improve held-out image quality enough to justify their cost.

### Controls and ablations

The [worker](../server/pipeline.py) extracts at 2 fps, up to 120 images. [Inference](../scripts/run_infer.py) samples evenly over the sorted images when their count exceeds `JOB_FRAMES` (default 31). On this clip, 2 fps yields exactly 31 images. Increasing that setting alone would supply no extra images. The 6 fps pool provides 94 candidates. The model accepts a variable number of views.

| ID | Selection rule | Pilot status |
| --- | --- | --- |
| K0 | Current uniform sampling | Measured |
| K1 | Frame quality Q only | Planned |
| K2 | K1 plus tracking score A | Planned |
| K3 | K2 plus grid coverage and motion score B | Planned |
| K4 | K3 plus residual motion after homography fitting, fixed count | Pilot below |
| K5 | Choose a count per clip using K4 paths and measured resource limits | Proposed policy |
| K6 | Sample uniformly from the candidate pool at exactly the count chosen by K5 | Planned control |

Use the same candidate pool, endpoint constraints and dynamic program for K1–K4 at 31 views. Disable unused terms without rescaling the others. Compare K0 with K4 to isolate placement at 31 views, K4 with K5 to vary the count under the same scoring rule, and K5 with K6 to isolate placement at the chosen count.

### Candidate features and score

1. Decode at 6 fps with FFmpeg. Apply orientation, center-crop a square and resize by area to 320 × 320 grayscale for scoring. The pilot produced 94 candidates. Match the region seen by AnySplat. Export selected original frames at full resolution in time order for the model's 448 × 448 preprocessing.
2. For frame `j`, compute Laplacian variance `L` with OpenCV `CV_32F`. Let `e` be the fraction of 8-bit pixels below 7 or above 248. The local median uses up to three neighbors on either side and the current frame.
3. Detect up to 350 Shi–Tomasi corners per source frame with quality level 0.01 and minimum separation 7 px. Track forward and back with pyramidal Lucas–Kanade (21 × 21 window, maximum level 3, 20 iterations, epsilon 0.03). Require both tracks to succeed, the destination to be inside the image and round-trip error below 1.5 px.
4. For each pair `i < j`, let `n` be the number of valid tracks, `o` their fraction of detected corners, `g` the fraction of occupied cells in a 4 × 4 grid on the source image, and `d` the median displacement in pixels. With fewer than 15 initial corners, return zeros. With fewer than four valid tracks, retain only `n` and `o`.
5. Fit a homography using RANSAC (2.5 px, 400 iterations, confidence 0.99). With at least 12 inliers, use the median reprojection residual `r` over all valid tracks, otherwise zero. Residual motion is a parallax proxy. Moving objects, planar surfaces and false matches can distort it.

~~~text
Q(j) = clip(0.5 + 0.7 ln((L(j) + 1) / (median(L[j-3 … j+3]) + 1)), 0, 1)
       - min(0.4, e(j))

A(i,j) = 0.35 o - 1.2 max(0, 1 - o/0.35) - 1.2 max(0, 1 - n/30)
B(i,j) = 0.15 g + 0.25 min(d/32, 1) - 0.25 max(0, (d-64)/64)
E(i,j) = A(i,j) + B(i,j) + 0.10 min(r/2, 1)

D(1,j) = 0.35 Q(j)                                  if j in {0, 1, 2}
D(k,j) = 0.35 Q(j) + max_i [D(k-1,i) + E(i,j)]      if 1 <= j-i <= 6
~~~

Use natural logarithms. Initialize unreachable states to negative infinity. Cache the 543 eligible pairs, store the best predecessor for each state and backtrack from the best of the last three candidates at `k = 31`. On ties, prefer the later predecessor and the earliest endpoint. The pilot used OpenCV seed 42 and four threads.

### Classroom pilot

These are **zero-based indices into the 6 fps candidate sequence**. All K0 scoring images matched the corresponding independently decoded 2 fps images exactly.

~~~text
K0    1  4  7 10 13 16 19 22 25 28 31 34 37 40 43 46 49 52 55 58 61 64 67 70 73 76 79 82 85 88 91
K4    2  7 11 14 17 20 24 27 32 37 40 44 47 50 53 56 59 62 64 66 68 70 72 74 76 78 80 82 86 90 92
~~~

| Selection | Mean track retention | Mean grid coverage | Weak pairs out of 30 | Fewest tracked points in a pair |
| --- | ---: | ---: | ---: | ---: |
| K0 | 52.6% | 49.8% | 9 | 7 |
| K4 | 58.2% | 59.4% | 3 | 25 |

A weak pair has `o < 0.35` **or** `n < 30`. Around 12 s, K0 tracked 8 points from 11.75 to 12.25 s. K4 tracked 100 from 11.75 to 12.08 s. The shorter interval helps here. The selector explicitly rewards tracking, so these diagnostics alone cannot establish a reconstruction gain.

### K5 · Choose the number of views per clip

For each clip, reuse the candidate features and compute K4 paths at several feasible counts. The proposed worker would run AnySplat once on the selected path. Do not compare raw cumulative scores across counts. Longer paths can collect more positive terms.

**Integration details.** At 6 fps the existing 120-image limit would cut off a long clip after 20 seconds. Score low-resolution frames across the entire video, preserve the timestamp mapping and decode only the chosen frames at full resolution. Pass the selected count to `--frames` or omit it so the old default cannot discard selected views. The local Windows helper `tools/run_local.ps1` also limits its argument to 31. The capacity probe called the model directly.

1. **Check capacity.** Profile peak allocated and reserved GPU memory, total device use and time to the first interactive Lite view by hardware, resolution and frame count. Limit the candidate counts to those with measured headroom for current GPU load, export and packing. Keep any operator ceiling explicit. Start from the last stable profile on an untested device.
2. **Cover the clip.** For N candidates and a requested count K ≥ 2, allow an index gap of at least `max(6, ceil((N-1)/(K-1)))`. Extend the pair cache as needed. For short clips, cap K at N and retain the worker's insufficient-frame check.
3. **Select a path.** As a starting rule, choose the smallest feasible K with at most 5% weak pairs and at most 10% redundant pairs. Flag a non-weak pair as redundant if `d < 8` and `r < 0.5` at 320 px. Tune these thresholds on development clips and freeze them before testing. Avoid treating pure rotation as evidence of 3D coverage.
4. **Handle failures.** If no path passes, minimize the weak-pair fraction, then redundancy, then K. Use uniform sampling when tracking is unreliable throughout. On GPU exhaustion, release the failed worker process and retry once with a smaller verified count. Log the requested and actual counts, selected timestamps and fallback reason.

On the classroom clip, scanning K = 16 through 48 on the CPU with the pilot's six-step gap gave 2 weak pairs out of 31 at K = 32 and 1 out of 32 at K = 33. The proposed rule first passes at **33 views** if capacity permits. This is a worked example on the development clip. Compare it with 36 and 40 views on independent imagery before deciding how much additional coverage is useful.

### Capacity probe with actual AnySplat inference

The same 94 candidates were exported at full resolution with FFmpeg JPEG quality 2. Each row uses its own K4 selection, 448 × 448 model inputs and a single synchronized forward pass on the 12 GiB RTX 4080 Laptop GPU. Camera shapes and finite poses, positions, scales, rotations and opacities were checked.

| Views | Weak pairs | Mean tracking | Inference (s) | Peak allocated (GiB) | Peak reserved (GiB) | Gaussians |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 31 | 3 / 30 | 58.2% | 7.401 | 7.911 | 9.213 | 4,251,565 |
| 33 | 1 / 32 | 60.9% | 6.233 | 8.241 | 9.309 | 4,499,123 |
| 36 | 1 / 35 | 65.7% | 12.966 | 8.740 | 9.990 | 4,862,503 |
| 40 | 1 / 39 | 69.2% | 10.543 | 9.403 | 10.768 | 5,240,561 |

The first process limited the PyTorch allocator to 9.35 GiB. It ran 31 and 33 views and hit that limit at 36 and 34. A fresh process with the service's native allocator and no added cap completed 36 and 40. Each process loaded the model once. The single-run timings exclude loading, selection, export, SOG generation and phone rendering. They cannot establish a speed ranking. Allocated and reserved memory overlap.

**Follow-up measurements.** The [extended sweep](../results/frame-sweep.md) compares the original 31-view input with higher counts, including matched uniform controls at 48, 64 and 80. The 39-view pass stayed at the process's baseline shared memory usage. Adaptive 48 improved mean SSIM over uniform 48 by 0.0082. Going from 80 to 88 views raised forward time from 35.2 to 189.6 seconds. Test 39 as a low-memory option and 44–56 for quality on this device. Check other scenes and packing costs before choosing a production limit.

The largest successful offline run used 144 views and took 1,660.4 s. It exceeded both the worker's 120-image extraction cap and its 1,200 s subprocess timeout. The exact hardware ceiling remains unknown.

## 3. G · Gaussian pruning and merging

**Hypothesis.** Removing a Gaussian has little effect when it contributes little across the observed views. Many translucent Gaussians can collectively form a visible surface. A global opacity threshold can therefore produce holes.

### Controls and ablations

Test **250,000, 500,000 and 1,000,000** Gaussians independently from the same source. The middle budget is experimental. At each budget B, encode SOG v3, decode and verify the actual count and bytes. Keep the raw reference and an unpruned SOG control to isolate encoding loss.

| ID | Rule | Pilot status |
| --- | --- | --- |
| G0 | Full DC-only PLY as rendering reference | Measured |
| G1 | Keep the B largest linear opacities | Lite measured |
| G2 | Rank by `opacity × (sx × sy × sz)^0.3` using linear scales | Planned |
| G3 | Current SplatTransform `--decimate-adaptive` merge | Lite measured |
| G4 | Protect regions with high rendering error, prune, then run G3 | Lite measured |
| G5 | Incorporate multi-view importance into the merge cost | Proposed |

G3 scores local merge error and combines neighboring primitives by moment matching. G1 and G2 delete entries outright. Compare against G3 when deciding whether to change the service.

### G4 pilot algorithm

Use the matching `classroom_poses.pt`. Camera indices below are **zero-based rows of the 31-pose file**, separate from the 94 candidate indices above.

- **Selection cameras** — `2, 6, 10, 14, 18, 22, 26, 29`.
- **Evaluation cameras** — `0, 4, 8, 12, 16, 20, 24, 28, 30`.

These sets are disjoint. All cameras were used during the original reconstruction, so this split tests compression fidelity.

1. Temporarily remove every Gaussian with linear opacity below 0.05. Render the full and filtered sets at each selection camera.
2. Mark pixels where the largest absolute RGB channel difference exceeds 0.035 on a [0, 1] scale. Build a summed-area table of the mask.
3. For each candidate with positive projected radius, query the clipped square around its projected center using the radius from gsplat. Restore it if the square intersects any marked pixel in any selection view. Also restore candidates with no positive radius in any selection view. This conservative footprint test approximates each Gaussian's individual impact.
4. Filter the original rows once, canonicalize them, run G3 to the target count and encode. If too few rows survive, restore more candidates or fall back to G3 on the original.

Of 1,016,890 candidates, the mask restored 653,069 and the coverage safeguard restored 4,127. The prepass removed 359,694 and kept 3,711,830.

### Rendering and measurements

Use gsplat 1.4.0, 448 × 448 RGB, SH degree 0, classic rasterization, black background, `packed=False`, near plane `1e-10` and radius clip 0.1. Invert the saved camera-to-world matrices and multiply the first two rows of normalized intrinsics by 448. Keep cameras fixed across variants.

Read raw AnySplat opacity as linear, exponentiate log scales and use quaternion fields in order `1, 2, 3, 0` for this exporter. [prepare.py](../server/prepare.py) converts opacity to logits and reorders quaternions for canonical PLY. Apply that conversion once. In decoded PLY use `opacity_linear` directly when present, otherwise apply sigmoid to `opacity`. Keep decoded quaternion order.

Clamp RGB to [0, 1] before computing per-view PSNR in dB and SSIM. Use `-10 log10(MSE)` and scikit-image RGB SSIM with `data_range=1`, Gaussian weights, sigma 1.5 and population covariance. Average per-view scores before rounding. Measure on rendered tensors before preview encoding.

| Stage and method | Gaussians | Mean PSNR | Worst PSNR | Mean SSIM | SOG bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prepass · drop all below 0.05 | 3,054,634 | 28.79 | 17.03 | 0.9546 | — |
| Prepass · opacity only, matched count | 3,711,830 | 41.66 | 27.10 | 0.9939 | — |
| Prepass · G4 restoration | 3,711,830 | 50.43 | 46.19 | 0.9990 | — |
| Lite · G1 | 250,000 | 7.82 | 6.21 | 0.1978 | 1,859,475 |
| Lite · G3 | 250,000 | 24.33 | 21.69 | 0.7866 | 3,091,391 |
| Lite · G4 | 250,000 | 24.08 | 21.79 | 0.7747 | 3,086,623 |

**The result changes after merging.** At the same intermediate count, restoration gained 8.77 dB over opacity ranking. At the final Lite budget, G4 lost 0.25 dB against G3. One paired run took 55.01 s for G3 merging and 47.64 s for G4 merging. Those times exclude the prepass, loading, conversion, encoding and transfer. End-to-end savings remain unverified.

### G5 proposal

Estimate how much a Gaussian contributes at each pixel. Let `alpha(i,v,p)` include the projected Gaussian footprint at pixel p in view v. Use a normalized Sobel gradient of the full render for optional edge protection.

~~~text
w(i,v,p) = alpha(i,v,p) × product over nearer j of (1 - alpha(j,v,p))
I(i,v)   = sum over pixels p of w(i,v,p) × (1 + beta × gradient(v,p))
I(i)     = 0.7 mean_v I(i,v) + 0.3 max_v I(i,v)
cost(i,j) = base_cost(i,j) × (1 + lambda × max(I_norm(i), I_norm(j)))
~~~

Test the unweighted baseline first, then visibility weighting, then edge protection. Define and log the normalization, beta and lambda before evaluation. Recompute or propagate importance after merges. Exact per-Gaussian accumulation and cost changes require renderer and merger work beyond the G4 prototype.

## 4. Next experiments and integration

1. **Capture and split.** Include a structured classroom, a low-texture corridor and a tabletop object. Reserve real test photos before selecting frames or tuning parameters. Use one independent camera calibration and register each reconstruction to the same evaluation poses using shared anchors. Report registration failures and exclude unaligned image pairs from pixel metrics.
2. **Run K first.** Reconstruct K0–K6 independently with the same weights. Compare uncompressed renders and then a fixed G3 profile against the real test views. Report PSNR, SSIM, LPIPS, scene coverage, success rate, selection and inference time, and peak GPU memory. Sweep 8/16/24/31/33/36/40 views where feasible. Extend to 48 or more only after measuring available memory.
3. **Run G separately.** Freeze a single reconstruction per scene. Compare G0–G5, including the unpruned encoding control. Save per-view scores, worst views and matched crops of windows, text and desk edges. Repeat cold and warm timings at least three times each and report medians with individual observations.
4. **Check the phone.** On a Redmi K70 Pro, record browser, network, canvas resolution and thermal conditions. Measure upload confirmation to first interaction, download, switching, active FPS and P95 frame time on the same 30 s path. Check offline interaction and record failures or WebGL context loss. Phone measurements are pending.
5. **Integrate only after comparison.** Proposed `server/keyframes.py` would supply ordered frames before inference without resampling. Proposed `server/pruning.py` would receive the raw PLY and poses before canonicalization. Keep the original camera framing and both independent profile budgets. Proposed `FRAME_STRATEGY` and `PRUNE_STRATEGY` switches would default to K0 and G3. Enable alternatives only when repeated tests show the intended benefit at acceptable quality and latency.

For each run, retain scene and run IDs, Git revision, local patches, software and hardware versions, seeds, settings, frame timestamps, camera splits, stage timings, artifact sizes, per-view metrics and failures. Store large files under ignored `outputs/` and publish only reviewed, anonymized summaries under `results/`. The pilot scripts and temporary comparison assets were exploratory and are absent from the repository.

## 5. Pilot provenance and references

Service baseline `9aa2825` on an RTX 4080 Laptop GPU. Local versions included PyTorch 2.11.0+cu128, OpenCV 4.11.0, NumPy 2.1.3, FFmpeg 9.0.2 and SplatTransform 3.13.1. Local input fingerprints (SHA-256) identify the exact artifacts for a repeat run.

~~~text
assets/d90472a1b5c4349b1edc6c89cc1bee6f_raw.mp4
c035f300240e0a0e77ebb675e18635cb8a1013c9d0d567893358262a77d66a61
outputs/local-31/classroom_gaussians.ply
1058a73a34e3ddd6f76045da062252520998a48bf18a35ba7589b9f13644c662
outputs/local-31/classroom_poses.pt
83b593934930969cca1dd6932aef6ae798d0a4ad70db3544c5c12c07e03f1b04
~~~

- [VGGT](https://arxiv.org/abs/2503.11651) · [AnySplat](https://arxiv.org/abs/2505.23716) · [3D Gaussian Splatting](https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/)
- [OpenCV optical flow](https://docs.opencv.org/4.13.0/d4/dee/tutorial_optical_flow.html) · [LightGaussian](https://arxiv.org/abs/2311.17245) · [PUP 3D-GS](https://arxiv.org/abs/2406.10219)
- [SplatTransform merge cost](https://github.com/playcanvas/splat-transform/blob/main/src/lib/decimate/edge-cost-cpu.ts) · [Moment matching](https://github.com/playcanvas/splat-transform/blob/main/src/lib/decimate/moment-match.ts) · [Project dependency versions](../server/package-lock.json)
