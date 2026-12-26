# SplatCam experiments on keyframe selection and Gaussian simplification

[System architecture](ARCHITECTURE.md) · [Chinese engineering notes](EXPERIMENT_DESIGN.zh-CN.md) · [Model credits](../THIRD_PARTY_NOTICES.md)

**Does adaptive selection improve reconstruction over the original worker's 2 fps input?** Compare image quality on the same held-out photographs from each clip at equal final Gaussian budgets. Report the downloadable Quality and Lite profiles first. Use uncompressed models and count-matched uniform controls to explain differences. The local experiment caps a forward pass at 80 inputs.

**The primary method follows the previous recommendation, K5b + F.** Estimate view demand from motion, then place frames using quality, tracking, coverage and hybrid spacing with a maximum gap. This changes the input from 31 to 47 views in the [classroom](../results/selection-pilot.md) and from 24 to 54 in the [indoor desk scene](../results/indoor-pilot.md). F reproduced the original H paths on both clips. Fixed 48 and the two explicit quota policies are ablations.

## 1. What each experiment measures

| Study | Change | Hold fixed | Primary comparison |
| --- | --- | --- | --- |
| K · Keyframes | Frame count and placement, with separate controls for each | Source clip, crop, pretrained weights, inference settings and renderer | Compare renders with **real photographs**. The pilot uses held-out video frames. Future tests will use independently calibrated cameras |
| G · Gaussians | Which Gaussians to remove or merge | One source PLY, its poses, view split, final count, encoding and renderer | Compare each decoded result with **renders of the original PLY** at the same cameras |

The pilot used a 15.61 s Redmi K70 Pro classroom clip. Study G uses the uniform K0 reconstruction with **4,071,524 Gaussians** in a 276,864,049-byte PLY. The K4 capacity probe below uses different frames. The [historical benchmark](../results/metrics.json) contains 4,062,946 Gaussians from another run. Keep these records separate.

Both studies keep the AnySplat and VGGT weights frozen. The [worker](../server/pipeline.py) now uses K5b + F by default and shares the [selector](../scripts/frame_selection.py) with the offline experiments. In the integration check all 47 classroom and 54 indoor source-resolution JPEGs matched the corresponding pilot inputs byte for byte.

## 2. K · Adaptive keyframe selection

### Primary experiment against fixed 2 fps

[Quality comparison](../results/quality-vs-2fps.md) · [Per-view scores](../results/quality-vs-2fps.json) · [Replay script](../scripts/quality_pilot.py)

1. **Test the whole method.** Keep the worker's original sampling phase for K0. Independently compress each reconstruction to 250,000 and 1,000,000 Gaussians, encode as SOG v3 and decode before rendering.
2. **Test placement.** U and F receive the same input count and 6 fps candidate pool. U spaces inputs uniformly. F uses the dynamic program. Comparing K0 with U changes count, sampling phase and endpoints together.
3. **Check the spread of the gains.** Report per-clip means, tenth-percentile PSNR, improved-view counts and examples of regressions. The 79 held-out images are correlated observations from two clips.

Arrows run from the original 2 fps worker to adaptive selection. PSNR and its tenth percentile (P10) are in dB. The final column counts views with higher PSNR. Differences use unrounded scores.

| Clip and profile | Inputs | PSNR | Δ PSNR | SSIM | Δ P10 | PSNR wins |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom · Quality | 31 → 47 | 19.963 → 20.093 | +0.130 | 0.7126 → 0.7241 | +0.800 | 23/45 |
| Classroom · Lite | 31 → 47 | 18.876 → 19.106 | +0.230 | 0.6672 → 0.6889 | +0.875 | 25/45 |
| Classroom · Raw | 31 → 47 | 20.718 → 20.923 | +0.204 | 0.7724 → 0.7826 | +0.724 | 31/45 |
| Indoor · Quality | 24 → 54 | 18.601 → 20.318 | +1.717 | 0.6177 → 0.7073 | +2.197 | 30/34 |
| Indoor · Lite | 24 → 54 | 18.048 → 19.884 | +1.837 | 0.5660 → 0.6752 | +2.458 | 31/34 |
| Indoor · Raw | 24 → 54 | 19.024 → 20.630 | +1.606 | 0.6750 → 0.7479 | +1.846 | 29/34 |

**The classroom gains concentrate in harder views. Indoor gains are more widespread.** Classroom Quality lost 0.246 dB on average in the first 10 seconds and gained 0.812 dB later. The cabinet doors show less ghosting at 13.149 s. Indoor Quality improved in 30 of 34 views. The monitor and desk mat align better with the photograph at 11.488 s, though small lettering remains blurry.

**Placement contributes at equal input counts.** In the order K0, matched uniform U and adaptive F, mean Quality PSNR went from 19.963 → 19.990 → 20.093 dB in the classroom and 18.601 → 19.507 → 20.318 dB indoors. F gained 0.103 and 0.811 dB over U respectively. The original H selections already met the gap limit on both clips, so this comparison cannot isolate a gain from enforcing the minimum density.

Both SOG profiles were decoded and rendered with gsplat using interpolated poses from each reconstruction. The results include pose error on two previously studied camera paths. Independent geometry accuracy, phone rendering and generalization to new scenes remain untested.

### Controls and ablations

The original worker extracted up to 120 images at 2 fps and subsampled them uniformly above 31 views. This yielded exactly 31 classroom images. The current worker selects 47 from 94 candidates at 6 fps. [Inference](../scripts/run_infer.py) consumes the entire selected sequence.

| ID | Selection rule | Pilot status |
| --- | --- | --- |
| K0 | Original uniform sampling | Measured |
| K1 | Frame quality Q only | Planned |
| K2 | K1 plus tracking score A | Planned |
| K3 | K2 plus grid coverage and motion score B | Planned |
| K4 | K3 plus residual motion after homography fitting, fixed count | Pilot below |
| K5a / K5b | Original weak-pair threshold / count from adjacent motion | Classroom 33 / 47, indoor desk 55 / 54 |
| K6 | Uniform over the same pool at the matched count | Measured |
| K7 | Best quality in each time bin | Measured at 48 |
| K8 | Allocate positions by cumulative activity | Measured at 48 |
| K9 | Add a time and motion spacing penalty to K4 | Both clips at 39, 48, both automatic counts and additional resource controls |
| K10 | Minimum sampling density and motion-weighted extra slots | [Paired tests on both videos](../results/density-pilot.md), including a gap-only control |

Use the same candidate pool, endpoint constraints and dynamic program for K1–K4 ablations. Disable unused terms without rescaling the others. K5 controls the count independently of placement. K0 keeps the original 2 fps reference.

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

### K5 · Choose the count before placing frames

**Cap one 448 × 448 forward pass at 80 views on this laptop for latency.** In the [historical stress test](../results/frame-sweep.md), shared GPU memory rose from a 0.080 GiB baseline at 39 views to 0.205 GiB at 40 and 8.143 GiB at 80. Inference jumped from 35.2 s at 80 to 189.6 s at 88. The new study stops at 80 and retains the historical rows for reference. Reduce the cap under load.

**Keep the candidate pool separate from the model input.** The worker analyzes 320 × 320 grayscale center crops at 6 fps, up to 360 candidates for a 60 s clip. For N candidates, set `C = min(N, 80, JOB_FRAMES)` and reject fewer than two usable frames. `JOB_FRAMES` defaults to 80 and can reduce the cap. The second decode uses the same time grid and exports only the final K original-resolution images in time order for a single AnySplat pass.

#### Count policies

- **K5a, original control.** Pick the smallest feasible K4 path with at most 5% weak pairs and 10% redundant pairs. A redundant pair is non-weak with `d < 8` and `r < 0.5`. The classroom pilot had 2/31 weak pairs at 32 views and 1/32 at 33. The rule first passed at 33. This measures tracking continuity and gives no guarantee of fidelity.
- **K5b, estimate demand from motion.** Use consecutive candidates at 320 × 320. Allow at least one interval per second and roughly one interval per 40 pixels of reliable motion. Clip displacement at 64 pixels per pair to limit outliers. Assign two intervals per second where tracking fails. The selector sees no evaluation images and needs no trial reconstructions.

~~~text
w(i) = max(1/6, min(d(i,i+1), 64) / 40)    for a reliable adjacent pair
w(i) = 2/6                                  for a weak adjacent pair
K    = min(C, max(2, 1 + ceil(sum(w))))
~~~

All 93 adjacent classroom pairs passed the tracking checks. Their weights sum to 45.0014, so K5b selects **47 views**. This is close to a rounding boundary. Check 46 and 48 as well. The 40 px target is a pilot setting. Using 36 or 44 px would give 51 or 42 views respectively. Rotations, moving objects and shake can all create flow without new 3D coverage.

#### Placement policies

Hold K fixed to isolate placement. K0 keeps the original worker's 2 fps phase. Other uniform controls round `linspace(0,N-1,K)` and include both endpoints.

| Policy | How it allocates inputs | Trade-off |
| --- | --- | --- |
| K6 · U uniform | Cover the timeline evenly, also useful if tracking fails | Can oversample pauses and miss fast turns |
| K7 · Q stratified quality | Split the sequence into K nearly equal contiguous bins. Choose the first maximum of Q in each | Cheap sharpness and exposure checks cannot ensure cross-bin matches |
| K8 · M motion | Pick K evenly spaced targets on cumulative activity. Use the nearest feasible candidate and reserve enough later frames | Only uses adjacent pairs. Can overemphasize fast rotations or moving objects |
| K4 · A adaptive | Optimize quality, tracking, grid coverage and parallax proxy by dynamic programming | Can concentrate on high-scoring regions |
| K9 · H hybrid | Penalize gaps in a blend of elapsed time and motion to protect slower regions | Requires multi-pair scoring. Compare with inexpensive U and Q |

With `T(j)=j/(N-1)` and `S(j)` the fraction of total activity accumulated before candidate j, use the following transition in K4.

~~~text
P(j)     = 0.5 T(j) + 0.5 S(j)
E_H(i,j) = E(i,j) - 0.35 ((K-1)(P(j)-P(i)) - 1)^2
~~~

Keep the K4 frame term, endpoint rules and backtracking. Compare A and H at equal K to isolate the spacing penalty. Compare A33 and A47 to isolate the count policy under the same placement rule. Avoid ranking raw cumulative scores across counts.

**Worker fallbacks.** If `ceil(N/3) > C`, select C evenly spaced views including both endpoints and record `density_infeasible`. Otherwise, if more than half of adjacent pairs are weak, select the centers of `max(2, ceil(N/3))` equal intervals and record `weak_tracking`. With reliable tracking, use the larger of the minimum density count and K5b. The private job file `worker.log` records grid rate, pool size, cap, actual count, zero-based grid indices and fallback reason. GPU memory failures still report `GPU_OOM`.

#### Classroom placement pilot

The [pilot report](../results/selection-pilot.md) reuses 45 held-out photographs from the same clip. Rendering interpolates the predicted camera path for each reconstruction, so errors include pose estimation. These rows hold the budget at 48 views.

| Method | First 10 s / rest | Mean PSNR ↑ | Mean SSIM ↑ | P10 PSNR ↑ |
| --- | ---: | ---: | ---: | ---: |
| U48 uniform | 31 / 17 | 20.659 | 0.7727 | 17.18 |
| Q48 stratified quality | 30 / 18 | 20.866 | 0.7806 | 17.82 |
| M48 motion | 26 / 22 | 20.610 | 0.7734 | 17.84 |
| A48 adaptive | 26 / 22 | 20.868 | 0.7809 | 18.05 |
| H48 hybrid | 28 / 20 | 20.927 | 0.7827 | 18.08 |

H48 allocated two more slots to the first 10 s than A48. The longest input gap fell from 0.67 to 0.50 s. Mean PSNR rose by about 0.11 dB in the first segment and fell by about 0.04 dB in the last. Q48 came close to A48 on the means and is a low-cost alternative. M48 and A48 have the same split yet differ in quality, so the exact frame choices also matter.

All 47 automatic H47 inputs also occur in H48. Their means differ by only 0.004 dB. H80 took 38.56 s and scored 0.152 dB below H47.

#### Second clip · indoor desk scene

The [indoor comparison](../results/indoor-pilot.md) reused the classroom settings. This 12.22 s video yields 24 inputs at the service rate and 73 candidates at 6 fps, limiting this comparison to 73 inputs. All selections bracket the same 34 withheld photos. K5b accumulated 52.9779 units of activity and selected 54 views. K5a first met the thresholds on a 55-view K4 path.

| Policy | Inputs | PSNR ↑ | SSIM ↑ | P10 PSNR ↑ |
| --- | ---: | ---: | ---: | ---: |
| K0 original worker baseline | 24 | 19.024 | 0.6750 | 15.98 |
| U39 uniform | 39 | 20.176 | 0.7256 | 17.25 |
| U48 uniform | 48 | 20.357 | 0.7356 | 17.38 |
| Q48 stratified quality | 48 | 20.391 | 0.7272 | 17.45 |
| H48 fixed hybrid | 48 | 20.149 | 0.7241 | 17.49 |
| U54 uniform | 54 | 19.985 | 0.7178 | 17.32 |
| A54 adaptive | 54 | 20.383 | 0.7349 | 17.52 |
| K5b + H automatic hybrid | 54 | 20.630 | 0.7479 | 17.82 |
| K5a + H tracking count with hybrid placement | 55 | 20.743 | 0.7508 | 17.92 |
| A64 adaptive | 64 | 20.757 | 0.7513 | 18.14 |
| H64 hybrid | 64 | 20.848 | 0.7569 | 18.07 |
| Full pool | 73 | 20.984 | 0.7594 | 18.49 |

**Separate placement from count.** At 48 inputs, H48 chose 16 views before 6 s and U48 chose 24. Each part has 17 test images. H48 lost 0.925 dB to U48 in the first part and gained 0.511 dB later. H54 increased the allocation to 20 and 34 inputs respectively. It beat H48 on 25 of 34 images for PSNR. The two selections share 40 inputs, so the comparison changes both count and placement.

**Quality and cost.** All 73 views gave the best mean scores, gaining 0.354 dB over H54. The gain was 0.653 dB in the first 6 s and 0.056 dB later. This produced 8.79 million Gaussians and reached a sampled Windows process peak of 6.27 GiB of shared GPU memory. U39 took 7.87 s and slightly exceeded H48 on both means. A next test could enforce a minimum sampling density per time interval at a fixed count, checking both early coverage and late quality. Two videos do not establish a general default.

#### K10 · Minimum sampling density and motion allocation

The [shared selector](../scripts/frame_selection.py) requires an input in every sliding window of three 6 fps candidates, including both ends. This guarantees two inputs per full second on the candidate grid. Raise K5b to at least `ceil(N / 3)` when possible. If even the cap cannot support this density, sample uniformly at the available budget and report `density_infeasible`. Neither clip needed a fallback or a change in count.

Keep K9 scoring and split each adjacent pair's clipped motion between its endpoints. **D** reserves two slots per full second and rounds motion-weighted extras by largest remainder. **C** assigns each candidate a base mass of 1/3 and distributes the balance by motion. Every prefix of the selection must stay within the floor and ceiling of cumulative demand. C was added after reviewing the classroom D results. **F** retains the original hybrid scores and imposes only the three-step gap limit, isolating the cost of computing fewer pairs.

| Video and input count | Original H | Per-second D | Continuous C |
| --- | ---: | ---: | ---: |
| Classroom, automatic 47 | 20.923 / 0.7826 | 20.718 / 0.7753 | 20.699 / 0.7732 |
| Indoor, automatic 54 | 20.630 / 0.7479 | 20.636 / 0.7444 | 20.566 / 0.7412 |
| Classroom, fixed 48 | 20.927 / 0.7827 | 20.683 / 0.7739 | 20.862 / 0.7789 |
| Indoor, fixed 48 | 20.149 / 0.7241 | 20.496 / 0.7380 | 20.449 / 0.7369 |

Cells show mean PSNR in dB and SSIM over 45 classroom and 34 indoor test images respectively. The original selections already satisfied the floor and F reproduced their exact input IDs. D gained 0.347 dB indoors at 48 inputs, but only 0.006 dB at 54 with a slight SSIM loss. Both D and C showed misalignment near 10.819 s in the classroom. These results support testing the gap limit with original scoring on additional scenes before enforcing quotas.

The [previous ablation](../results/density-pilot.md) retains timing and per-view records. The primary experiment rebuilt the full model and both SOG profiles for F. Selection time alone cannot measure the delay from upload to interaction.

### Classroom capacity probe with actual AnySplat inference

The same 94 candidates were exported at full resolution with FFmpeg JPEG quality 2. Each row uses its own K4 selection, 448 × 448 model inputs and a single synchronized forward pass on the 12 GiB RTX 4080 Laptop GPU. Camera shapes and finite poses, positions, scales, rotations and opacities were checked.

| Views | Weak pairs | Mean tracking | Inference (s) | Peak allocated (GiB) | Peak reserved (GiB) | Gaussians |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 31 | 3 / 30 | 58.2% | 7.401 | 7.911 | 9.213 | 4,251,565 |
| 33 | 1 / 32 | 60.9% | 6.233 | 8.241 | 9.309 | 4,499,123 |
| 36 | 1 / 35 | 65.7% | 12.966 | 8.740 | 9.990 | 4,862,503 |
| 40 | 1 / 39 | 69.2% | 10.543 | 9.403 | 10.768 | 5,240,561 |

The first process limited the PyTorch allocator to 9.35 GiB. It ran 31 and 33 views and hit that limit at 36 and 34. A fresh process with the service's native allocator and no added cap completed 36 and 40. Each process loaded the model once. The single-run timings exclude loading, selection, export, SOG generation and phone rendering. They cannot establish a speed ranking. Allocated and reserved memory overlap.

**Follow-up measurements.** The [extended sweep](../results/frame-sweep.md) compares the original 31-view input with higher counts, including matched uniform controls at 48, 64 and 80. The 39-view pass stayed at the process's baseline shared memory usage. Adaptive 48 improved mean SSIM over uniform 48 by 0.0082. Going from 80 to 88 views raised forward time from 35.2 to 189.6 seconds. Test 39 as a low-memory option and 44–56 for quality on this device. The current service caps inputs at 80.

The largest successful offline run used 144 views and took 1,660.4 s. It exceeded both the original worker's 120-image extraction cap and its 1,200 s subprocess timeout. The exact hardware ceiling remains unknown.

## 3. G · Gaussian pruning and merging

**Hypothesis.** Removing a Gaussian has little effect when it contributes little across the observed views. Many translucent Gaussians can collectively form a visible surface. A global opacity threshold can therefore produce holes.

### Controls and ablations

Test **250,000, 500,000 and 1,000,000** Gaussians independently from the same source. The middle budget is experimental. At each budget B, encode SOG v3, decode and verify the actual count and bytes. Keep the raw reference and an unpruned SOG control to isolate encoding loss.

| ID | Rule | Pilot status |
| --- | --- | --- |
| G0 | Full DC-only PLY as rendering reference | Measured |
| G1 | Keep the B largest linear opacities | Lite measured |
| G2 | Rank by `opacity × (sx × sy × sz)^0.3` using linear scales | Planned |
| G3 | Current SplatTransform `--decimate-adaptive` merge | Lite and Quality measured |
| G4 | Protect regions with high rendering error, prune, then run G3 | Lite measured |
| G5 | Incorporate multi-view importance into the merge cost | Proposed |

G3 scores local merge error and combines neighboring primitives by moment matching. G1 and G2 delete entries outright. Compare against G3 when deciding whether to change the service.

### Sharing adaptive merge generations

The [two-profile study](../results/packing-pilot.md) reused the first two complete merge generations of G3 before splitting into separate Lite and Quality branches. Combined tool times fell from 122.99 to 68.47 s for the classroom and from 148.18 to 80.43 s indoors. All four PLYs and SOG contents matched the independent runs byte for byte. The gain occurs mainly after Lite is available. Faster uniform merging and a G2 prefilter both lost quality on some views. The [worker](../server/pipeline.py) now uses [shared packing](../scripts/gaussian_packing.py) by default. Independent packing remains the comparison and fallback. See the [measurements](../results/packing-pilot.json) and [replay script](../scripts/packing_pilot.py).

The [integration and resampling study](../results/shared-packing.md) verified the deployed code path through the local API. Sharing is a scheduling optimization. The separate [offline sampler](../scripts/resampling_pilot.py) tests fixed-size selection with opacity compensation and optional multi-view footprint weighting. At 4,194,304 retained rows the projected variant reduced total time by 19.6% and 25.4% relative to the frozen Shared runs, but indoor Quality SSIM fell by 0.0089. It remains experimental.

### Adaptive pre-merge budget and local protection

The [worker](../server/README.md#adaptive-gaussian-pruning) now runs [adaptive pruning](../scripts/adaptive_pruning.py) by default above the Quality budget. It assigns centers to the highest-resolution sampled input view, protects one representative per nonempty 4×4 tile and favors strong image gradients. Estimated demand uses opacity and projected radius. Sampling uses approximate projected area at that budget, followed by bounded tile-wise opacity correction. Rounding up near a complete merge generation lets both profiles reuse more work. Lite and Quality stay at 250,000 and 1,000,000 rows. See the [paired study](../results/adaptive-pruning.md) and [per-view results](../results/adaptive-pruning.json) for timing, edge errors and limitations.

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
2. **Repeat K on new scenes.** Freeze the 40 px target and hybrid weights. Compare K0, K5b + F and count-matched U on the Quality and Lite profiles of G3. Report per-scene PSNR, SSIM, LPIPS, P10 PSNR, fraction of improved views, coverage and success rate. Use raw models, K5a, A, H, fixed Q48 and H48 for ablations. Apply C to all fixed controls too. Check memory and end-to-end latency separately at 39, 64 and 80 inputs.
3. **Run G separately.** Freeze a single reconstruction per scene. Compare G0–G5, including the unpruned encoding control. Save per-view scores, worst views and matched crops of windows, text and desk edges. Repeat cold and warm timings at least three times each and report medians with individual observations.
4. **Check the phone.** On a Redmi K70 Pro, record browser, network, canvas resolution and thermal conditions. Measure upload confirmation to first interaction, download, switching, active FPS and P95 frame time on the same 30 s path. Check offline interaction and record failures or WebGL context loss. Phone measurements are pending.
5. **Hold the selector fixed during pruning experiments.** The worker uses K5b + F and G3 with shared merge generations. Reuse the same inputs and raw reconstruction, keeping initial camera framing and both profile budgets fixed. Check quality and latency before changing compression.

For each run, retain scene and run IDs, Git revision, local patches, software and hardware versions, seeds, settings, frame timestamps, camera splits, stage timings, artifact sizes, per-view metrics and failures. Store large files under ignored `outputs/` and publish only reviewed, anonymized summaries under `results/`. The [selection pilot](../scripts/selection_pilot.py) and [replay script](../scripts/replay_frame_sweep.py) are tracked.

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
