# Minimum sampling density with motion-weighted placement

[Experiment design](../docs/EXPERIMENT_DESIGN.md) · [Measurements and selected frame IDs](density-pilot.json) · [Selector](../scripts/selection_pilot.py) · [Paired replay](../scripts/density_pilot.py)

**Keep the hybrid score and test the shorter gap limit first.** Both explicit motion allocations cut selection time by about half. Neither improved automatic-count quality consistently across these videos. At 48 inputs both helped the indoor clip and hurt the classroom. Checking the gap constraint alone reproduced every baseline input in both scenes at both counts.

## What changed

The baseline H uses the previous K5b count and K9 hybrid placement. It allows up to six candidate steps between inputs. Both new policies use the same motion budget, image quality, tracking, grid coverage, displacement, homography residual and hybrid spacing reward. They restrict the dynamic program to at most **three steps** and constrain how many inputs go to different parts of the clip.

With 6 fps candidates, every sliding window of three consecutive slots must contain an input. This gives at least two inputs per full second on the candidate grid. The first and last windows are included. Variable source timestamps can differ slightly from the nominal half-second spacing. Both old automatic selections already satisfied this bound on these two clips. The quality changes here come from reallocating the available views.

- **Budget.** Raise the original count to at least `ceil(N / 3)` when feasible. The original counts already exceeded the minima of 32 and 25 on the two videos. Keep the 80-view cap. If a cap or fixed count makes coverage impossible, use the available count uniformly over the clip and report `density_infeasible`. A majority of unreliable adjacent matches triggers uniform sampling with a `weak_tracking` flag. Neither fallback was needed in the tests.
- **Motion.** Give each end of an adjacent pair half its median tracked displacement. Clip displacement at 64 px in the 320 × 320 scoring images. An unreliable pair contributes the equivalent of the original 2 fps fallback, `40 × 2 / 6` px. When a region reaches capacity, redistribute the excess proportionally among the remaining regions. If all remaining weights are zero, use the remaining capacities.
- **D, per-second allocation.** Reserve two places in each block of six candidates and `ceil(length / 3)` in a partial final block. Distribute remaining places by each block's motion. Round by largest remainder with chronological tie breaking. Restrict each input rank in the dynamic program to its assigned block.
- **C, continuous allocation.** After inspecting D on the classroom clip, test whether strict block boundaries caused the losses. Assign each candidate an initial mass of 1/3. Distribute the remaining `K − N / 3` by motion, capping mass at one per candidate. After every candidate, the number selected must match either the floor or the ceiling of cumulative mass. This permits placements to cross whole-second boundaries. C is exploratory and uses the same two clips.

Only frame pairs with gaps up to three need optical flow for D and C. This reduces the pair count from 543 to 276 in the classroom and from 417 to 213 indoors. Both policies also narrow the dynamic program to the feasible positions for each input rank.

### Control with the gap limit alone

**F** retains H's original motion and time weighting and removes only transitions beyond the three-step limit. It has no additional quotas. A separate CPU comparison verified exact ordered source ID equality for H and F on both automatic counts and both fixed 48 controls. Tightening the gap leaves the original optimal path available on these clips. The H reconstructions therefore apply directly to F. F has no separate GPU trial.

| Clip | Automatic inputs | H selection (ms) | F selection (ms) | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Classroom | 47 | 1003.38 | 520.28 | 48.1% |
| Indoor | 54 | 1250.16 | 663.49 | 46.9% |

## Automatic counts

Each new policy had its own paired run with H. Scores are mean PSNR in dB, mean SSIM and the tenth percentile of PSNR. Times are in seconds. The last column adds the two stage medians. The H timings vary across runs even though the input IDs agree.

| Paired run | Method | PSNR | SSIM | P10 | Selection | Forward | Sum |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom D | H47 | 20.923 | 0.7826 | 18.12 | 0.973 | 11.137 | 12.110 |
| Classroom D | D47 | 20.718 | 0.7753 | 17.51 | 0.498 | 11.202 | 11.700 |
| Classroom C | H47 | 20.923 | 0.7826 | 18.12 | 1.015 | 11.238 | 12.253 |
| Classroom C | C47 | 20.699 | 0.7732 | 17.62 | 0.528 | 11.489 | 12.017 |
| Indoor D | H54 | 20.630 | 0.7479 | 17.82 | 1.233 | 16.162 | 17.394 |
| Indoor D | D54 | 20.636 | 0.7444 | 17.81 | 0.655 | 16.453 | 17.108 |
| Indoor C | H54 | 20.630 | 0.7479 | 17.82 | 1.262 | 16.219 | 17.481 |
| Indoor C | C54 | 20.566 | 0.7412 | 17.77 | 0.659 | 16.187 | 16.846 |

Selection took 47–49% less time. The sum of stage medians fell by 0.41 s in the classroom and 0.29 s indoors with D, and by 0.24 s and 0.64 s respectively with C. Forward times did not consistently improve at matched counts.

**The same mean can hide local losses.** D47 improved PSNR in 28 of 45 classroom views but reduced the mean by 0.204 dB. Its mean change was +0.015 dB before 10 s and −0.603 dB later. D54 placed 23 indoor inputs in the first 6 s and 31 later, compared with H54's 20 and 34. Its mean changes were +0.131 dB and −0.119 dB across those equal-sized sets of test images. The overall gain of 0.006 dB coincided with a 0.0035 drop in SSIM.

## Fixed 48 inputs

| Paired run | Method | PSNR | SSIM | P10 | Forward (s) |
| --- | --- | ---: | ---: | ---: | ---: |
| Classroom D | H48 | 20.927 | 0.7827 | 18.08 | 12.242 |
| Classroom D | D48 | 20.683 | 0.7739 | 17.50 | 11.950 |
| Classroom C | H48 | 20.927 | 0.7827 | 18.08 | 12.416 |
| Classroom C | C48 | 20.862 | 0.7789 | 17.97 | 12.182 |
| Indoor D | H48 | 20.149 | 0.7241 | 17.49 | 12.761 |
| Indoor D | D48 | 20.496 | 0.7380 | 17.38 | 12.520 |
| Indoor C | H48 | 20.149 | 0.7241 | 17.49 | 12.629 |
| Indoor C | C48 | 20.449 | 0.7369 | 17.06 | 12.284 |

Each fixed-count row is a single forward pass. H appears twice per scene, once for each new policy. The indoor D48 gain of 0.347 dB came mainly from the first 6 s (+0.827 dB) while the second segment lost 0.134 dB. In the classroom D48 lost 0.244 dB overall. C48 reduced the classroom loss to 0.065 dB and gained 0.299 dB indoors. The lower-tail PSNR for both new methods was below H48 on both clips.

## How individual views changed

- **Classroom at 10.819 s.** The real frame is 324. H47 interpolated between source frames 321 and 331. D47 and C47 instead used 316 and 326. These gaps have almost the same duration. The D47 render shows the green board at the right edge where the reference shows the side wall, with a large shift in the window and lectern. PSNR fell from 18.19 to 13.20 dB. C47 reached 14.33 dB. This is consistent with an alignment error. Separate camera calibration would be needed to isolate pose error from reconstruction quality.
- **Indoor window at 3.825 s.** H48 bracketed frame 114 with 106 and 121. D48 shortened the interval to 106 and 116. PSNR rose from 18.75 to 23.21 dB and SSIM from 0.569 to 0.753. The window frame and curtain align more closely.
- **Indoor scene at 6.151 s.** H54 bracketed frame 184 with 181 and 186. D54 used 181 and 191. PSNR fell from 19.19 to 17.76 dB. Adding coverage earlier costs opportunities later under a fixed budget.

## Method and limits

The tests reuse the [classroom split](frame-sweep.json) with 94 candidates and 45 held-out photographs and the [indoor split](indoor-pilot.json) with 73 candidates and 34 held-out photographs. The 40 forward passes produced 1,580 renders including repeats. Source indices and timestamps are unchanged. No test frame enters selection or inference. The [rendering protocol](frame-sweep.md#method-and-limits) uses frozen AnySplat and VGGT weights, 448 × 448 inputs, unpruned Gaussians, the DC color band and each model's own interpolated camera trajectory. Scores include pose and timing error. Both clips had already been used in previous evaluations.

Each comparison runs in its own process. The first two GPU passes use H48 and its fixed-count counterpart. Four automatic pairs then run in the order H/new, new/H, new/H, H/new. The table uses first-pass quality and median synchronized forward time. Repeated runs on the same inputs must give the same Gaussian count and agree per view within 0.0001 dB and 0.00001 SSIM. The repeated measurements describe timing variability on this laptop. They do not add independent scene samples.

Selection timing starts with decoded 320 × 320 grayscale candidates and includes scoring, budgeting and placement. Each selector uses four OpenCV threads, seed 42, one warm-up and four timed calls in the same paired order, before loading the GPU model. The sum of the selection and forward medians excludes decoding, loading weights, input preparation, evaluation rendering, export and mobile packaging.

## Reproduction

Run from the repository root in the configured inference environment. Output directories must be new. Use `--select-only` to reproduce the input IDs and CPU timings without running the model. Each GPU run writes `selection.json`, per-run previews and scores, and `summary.json`. The published JSON combines four GPU summaries and two selection-only records by directory name. Raw inputs and images stay local.

~~~powershell
$python = '.\envs\anysplat\Scripts\python.exe'
$classroom = (Get-ChildItem assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
$split = Get-Content results/indoor-pilot.json -Raw | ConvertFrom-Json
$indoor = Get-ChildItem data/jobs -Recurse -Filter input.mp4 |
    Where-Object { (Get-FileHash -LiteralPath $_.FullName).Hash -eq $split.video_sha256 } |
    Select-Object -First 1 -ExpandProperty FullName
& $python -m unittest scripts.test_selection_pilot
& $python scripts/density_pilot.py $classroom --out outputs/density-repeat/classroom
& $python scripts/density_pilot.py $indoor --out outputs/density-repeat/indoor
& $python scripts/density_pilot.py $classroom --continuous --out outputs/density-repeat/classroom-continuous
& $python scripts/density_pilot.py $indoor --continuous --out outputs/density-repeat/indoor-continuous
& $python scripts/density_pilot.py $classroom --floor-only --select-only --out outputs/density-repeat/classroom-floor
& $python scripts/density_pilot.py $indoor --floor-only --select-only --out outputs/density-repeat/indoor-floor
~~~
