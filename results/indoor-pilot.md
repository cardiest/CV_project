# View selection on a second video

[Experiment design](../docs/EXPERIMENT_DESIGN.md) · [Frame IDs and measurements](indoor-pilot.json) · [Classroom comparison](selection-pilot.md)

**The motion rule chose more inputs for the shorter clip.** With the classroom settings frozen, it selected 54 inputs from 12.22 s of indoor footage and 47 from 15.61 s in the classroom. Relative to fixed hybrid 48, automatic selection gained 0.481 dB and 0.0239 SSIM indoors and lost about 0.004 dB in the classroom.

**Highest measured fidelity came from all 73 candidates.** Mean PSNR reached 20.984 dB and SSIM reached 0.7594. Compared with the service baseline, PSNR increased by 1.960 dB and SSIM by 0.0844. At 39 inputs uniform placement already scored slightly higher on both means than hybrid 48. Keep a uniform control at smaller budgets and evaluate the latency cost of larger inputs before changing service defaults.

## Split and controls

The original recording stays local. Its SHA-256 identifies the matching split in the [manifest](indoor-pilot.json). All indices are zero-based. All 366 decoded frames have distinct checksums.

- **B24** uses the worker's 2 fps phase. The 31-view limit never binds. **U24** instead rounds evenly spaced indices across the 6 fps pool including both ends.
- **Candidates** come from FFmpeg at 6 fps. The 73 distinct frames include all 24 baseline inputs. Using the whole pool gives one common selection, U73. The 80-view cap leaves seven slots unused.
- **Evaluation** uses FFmpeg at 3 fps, yielding 37 different source frames outside the candidate pool. Keep timestamps strictly between the third and third-from-last candidates to allow the endpoint slack in the dynamic program. This leaves 34 photographs from 0.489 to 11.488 s, bracketed by every selection. JPEGs from all three rates matched their corresponding native-rate extractions byte for byte.
- **Count** uses only the 6 fps pool. K5b marked 2 of 72 adjacent pairs weak. The activity sum of 52.9779 gives 54 inputs after rounding up and adding one. K5a first met both thresholds at 55. The 54-view K4 path had 3/53 weak pairs and the 55-view path had 2/54, both with zero redundant pairs.
- **Placement** uses U for uniform, Q for maximum quality in each contiguous bin, M for motion quantiles, A for the original K4 dynamic program and H for K4 with a spacing penalty. The 40 px target, equal time and motion weights and penalty of 0.35 were fixed before this test. K5b + H gives H54 and K5a + H gives H55. The extra 24-view placements separate sampling phase and placement from an increase in count.

## Measurements

Each row gives the mean of 34 per-image scores and the tenth percentile of PSNR. Higher values indicate better agreement with the withheld images. The model used all selected inputs in one 448 × 448 forward pass on the RTX 4080 Laptop GPU. Timings cover synchronized inference only. Peak allocation is the PyTorch allocator statistic in GiB. The manifest also stores peak reserved memory, which includes allocated memory.

| Policy | PSNR (dB) | SSIM | P10 (dB) | Forward (s) | Allocated (GiB) | Gaussians |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B24 | 19.024 | 0.6750 | 15.98 | 4.52 | 6.74 | 3,615,787 |
| U24 | 19.263 | 0.6858 | 16.32 | 4.54 | 6.74 | 3,638,217 |
| A24 | 18.850 | 0.6641 | 14.89 | 4.12 | 6.74 | 3,702,279 |
| H24 | 18.950 | 0.6745 | 15.08 | 4.13 | 6.74 | 3,698,931 |
| U39 | 20.176 | 0.7256 | 17.25 | 7.87 | 9.24 | 5,453,310 |
| A39 | 19.907 | 0.7092 | 16.48 | 7.84 | 9.24 | 5,431,097 |
| H39 | 19.814 | 0.7083 | 16.62 | 7.86 | 9.24 | 5,398,514 |
| U48 | 20.357 | 0.7356 | 17.38 | 13.76 | 10.73 | 6,315,167 |
| Q48 | 20.391 | 0.7272 | 17.45 | 13.30 | 10.73 | 6,322,605 |
| M48 | 20.258 | 0.7290 | 17.12 | 13.53 | 10.73 | 6,457,646 |
| A48 | 20.069 | 0.7196 | 17.51 | 13.62 | 10.73 | 6,416,388 |
| H48 | 20.149 | 0.7241 | 17.49 | 13.89 / 12.37 | 10.73 | 6,393,253 |
| U54 | 19.985 | 0.7178 | 17.32 | 18.86 | 11.73 | 6,993,735 |
| A54 | 20.383 | 0.7349 | 17.52 | 128.79 / 16.47 | 11.73 | 7,114,634 |
| H54 | 20.630 | 0.7479 | 17.82 | 27.96 / 16.28 | 11.73 | 7,080,361 |
| U55 | 20.596 | 0.7403 | 17.39 | 17.60 | 11.89 | 7,101,112 |
| A55 | 20.541 | 0.7399 | 17.97 | 17.62 | 11.89 | 7,226,507 |
| H55 | 20.743 | 0.7508 | 17.92 | 17.81 | 11.89 | 7,160,937 |
| U64 | 20.362 | 0.7404 | 17.66 | 23.60 | 13.39 | 7,935,669 |
| A64 | 20.757 | 0.7513 | 18.14 | 22.88 | 13.39 | 8,077,773 |
| H64 | 20.848 | 0.7569 | 18.07 | 39.81 | 13.39 | 8,010,494 |
| U73 | 20.984 | 0.7594 | 18.49 | 30.10 | 14.89 | 8,786,084 |

**Repeatability.** The two commands below ran in separate processes with the same weights. The table lists both forward times for repeated selections. The first pass supplies the quality scores. A54 took 128.79 s and then 16.47 s. H54 took 27.96 s and then 16.28 s. A54, H54 and H48 each reproduced their Gaussian count and per-image scores within 0.0001 dB PSNR and 0.00001 SSIM. The timing outlier did not recur. Avoid inferring a speed ranking from a single run.

**Memory.** Windows GPU Process Memory counters sampled approximately every 350 ms during the latter part of the first run showed shared usage near 0.08 GiB at 39 views, peaking at about 3.21 GiB for H55, 4.48 GiB for H64 and 6.27 GiB for the full pool. Sampling started partway through A54 and already showed shared usage above 2.5 GiB. These samples cannot establish the cause of the timing outlier. Peak PyTorch allocation can exceed the GPU's 12 GiB dedicated memory under Windows.

## Where placement helped

**At 48 inputs the ranking changed across clips.** H48 led the classroom comparison. On this clip Q48 had the best mean PSNR at 48 and U48 had the best mean SSIM. Splitting at 6 s gives 17 test views per segment. H48 placed 16/32 inputs across the segments versus 24/24 for U48. Its PSNR relative to U48 changed from −0.925 dB early to +0.511 dB later.

**Two example timestamps show the trade-off.** At 3.825 s, source frame 114 near the window falls between 106 and 121 for H48 and between 106 and 116 for H54. PSNR rose from 18.75 to 22.97 dB. At 9.822 s, source frame 294 near the chairs falls between 291 and 296 for both. The two scores were 24.87 and 24.86 dB. U48 reached 23.44 and 20.86 dB at those same timestamps.

**At 54 inputs H beat U by 0.645 dB and A by 0.248 dB.** H54 beat U54 in 17/34 images by PSNR and 24/34 by SSIM. The mean PSNR difference came mostly from the second segment (+1.502 dB versus −0.211 dB early). H54 beat H48 on 25/34 images for PSNR. The two selections share 40 inputs. Their mean PSNR difference was +0.111 dB on the 18 images with identical bracketing input IDs and +0.897 dB on the other 16. The effect includes both camera interpolation and scene reconstruction.

**H55 had a small advantage over H54.** They share 51 inputs. H55 increased mean PSNR by 0.113 dB and SSIM by 0.0029. The two count rules chose nearly the same budget here, while the classroom rules differed by 14 inputs. Two clips cannot establish which count rule generalizes better.

**Extra views helped more at the start.** The full pool gained 0.354 dB over H54 on average, with a 0.653 dB gain before 6 s and 0.056 dB thereafter. It improved PSNR in 25/34 images and SSIM in 18/34. H64 was closer, trailing the full pool by 0.136 dB and 0.0025 SSIM. A follow-up test could reserve a minimum sampling density throughout the clip before assigning extra views to higher motion. Keep the total count fixed for that comparison.

## Cost of selection

These CPU times use predecoded 320 × 320 grayscale candidates, four OpenCV threads, a warm-up and three timed calls. Each call recomputed its features and returned the recorded input IDs. They exclude video decoding and GPU inference. The GPU experiment was running concurrently, so treat these as indicative costs.

| Policy | Three measurements (ms) | Median (ms) |
| --- | ---: | ---: |
| Q48 | 39.51 / 40.47 / 39.25 | 39.51 |
| M48 | 260.17 / 252.55 / 247.22 | 252.55 |
| K5b + H54 | 1249.55 / 1254.75 / 1268.00 | 1254.75 |
| K5a + A55 | 1415.21 / 1428.65 / 1457.62 | 1428.65 |

## Scope and replay

The [rendering protocol](frame-sweep.md#method-and-limits) uses frozen AnySplat and VGGT weights, full unpruned Gaussians and the DC color band. Each model predicts its own camera trajectory. Poses and intrinsics are interpolated at the same original timestamps. Scores use floating-point RGB before JPEG preview encoding. Camera errors, blur, reflections and moving subjects can all affect the result. The withheld images are correlated observations from one recording. They do not measure absolute geometric accuracy, the simplified mobile models or time to first interaction.

Use the configured local Python environment and a new output directory. The commands identify the retained video by its hash, regenerate selections on CPU and replay the recorded inputs on the GPU. The images stay under ignored `outputs/`.

~~~powershell
$python = '.\envs\anysplat\Scripts\python.exe'
$split = Get-Content results/indoor-pilot.json -Raw | ConvertFrom-Json
$clip = Get-ChildItem -Path data/jobs -Recurse -Filter input.mp4 |
    Where-Object { (Get-FileHash -LiteralPath $_.FullName).Hash -eq $split.video_sha256 } |
    Select-Object -First 1 -ExpandProperty FullName
& $python scripts/selection_pilot.py $clip
& $python scripts/replay_frame_sweep.py $clip b24 h54 h48 q48 u48 a48 m48 u54 a54 h39 u39 a39 h55 a55 u55 u64 a64 h64 u73 --out outputs/indoor-replay
& $python scripts/replay_frame_sweep.py $clip u24 a24 h24 a54 h54 h48 --out outputs/indoor-repeat
~~~
