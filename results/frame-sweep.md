# Classroom reconstruction at different input counts

[Experiment design](../docs/EXPERIMENT_DESIGN.md) · [Measurements and exact frame split](frame-sweep.json) · [Replay script](../scripts/replay_frame_sweep.py)

## Main findings

**Try 48 adaptive views first on this clip.** A48 scored 20.87 dB and 0.7809 SSIM. A56 scored 20.88 dB and 0.7783 SSIM. Their mean PSNR difference was only 0.014 dB. The larger input produced about 860,000 more Gaussians. Measure the final mobile package before spending that extra budget.

- **For low memory use**, A39 took 7.4 s and reached 20.79 dB. It was the largest tested input with shared usage still at the 0.080 GiB process baseline. A40 reached 0.205 GiB. Treat that crossing as load-dependent.
- **For responsiveness**, A80 completed in 35.2 s. A88 took 189.6 s for a mean gain of 0.018 dB. Both ranked below A48 in mean PSNR and SSIM.
- **For capacity**, X120 filled the [worker's extraction limit](../server/pipeline.py) and completed in 485.9 s with 15.75 GiB peak shared GPU memory. This clip yields only 31 frames under the current 2 fps setting. The benchmark supplied the larger sets directly to the model.
- **The largest successful offline run was 144 views.** X144 took 1,660.4 s, exceeded the worker's 1,200 s subprocess timeout and reached 20.55 GiB of shared GPU memory. The minimum available Windows commit headroom sampled during this process was 5.81 GiB. We stopped increasing the count to avoid exhausting system memory. No out-of-memory error occurred, so the exact hardware ceiling remains unknown. X144 scored below U31 on both means.

## Measured capacity and fidelity

Each row covers one selection from the same 15.61 s classroom video on a Windows laptop with an RTX 4080 Laptop GPU (12 GiB dedicated) and 64 GiB of RAM. U denotes uniform sampling, A uses the adaptive placement score and X extends the 94-frame pool. The model saw all selected frames in one forward pass at 448 × 448. Every successful run passed the camera shape and finite-value checks. Each quality column aggregates the same 45 held-out real images. Higher PSNR and SSIM indicate a closer match. P10 is the tenth percentile of per-image PSNR and highlights difficult views.

| Input | Forward (s) | Allocated / reserved (GiB) | Dedicated / shared (GiB) | Gaussians | PSNR (dB) | SSIM | P10 (dB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| U31 | 6.80 | 7.91 / 9.21 | 9.20 / 0.08 | 4,071,524 | 20.72 | 0.7724 | 17.39 |
| A31 | 6.18 | 7.91 / 9.21 | 9.42 / 0.08 | 4,251,565 | 20.50 | 0.7641 | 17.64 |
| A33 | 6.81 | 8.24 / 9.41 | 9.62 / 0.08 | 4,499,123 | 20.61 | 0.7691 | 17.79 |
| A36 | 7.60 | 8.74 / 9.99 | 10.20 / 0.08 | 4,862,503 | 20.72 | 0.7730 | 17.86 |
| A37 | 7.42 | 8.90 / 10.15 | 10.24 / 0.08 | 4,984,722 | 20.72 | 0.7729 | 17.79 |
| A38 | 7.21 | 9.07 / 10.19 | 10.28 / 0.08 | 5,096,421 | 20.71 | 0.7740 | 17.92 |
| A39 | 7.40 | 9.24 / 10.54 | 10.61 / 0.08 | 5,181,423 | 20.79 | 0.7753 | 18.08 |
| A40 | 9.03 | 9.40 / 10.77 | 10.67 / 0.20 | 5,240,561 | 20.74 | 0.7756 | 18.11 |
| A42 | 14.95 | 9.74 / 10.97 | 10.83 / 0.46 | 5,456,123 | 20.76 | 0.7766 | 17.98 |
| A44 | 10.44 | 10.07 / 11.67 | 10.82 / 1.14 | 5,647,721 | 20.84 | 0.7789 | 18.03 |
| A46 | 10.35 | 10.40 / 11.87 | 10.83 / 1.33 | 5,874,409 | 20.88 | 0.7798 | 18.02 |
| U48 | 11.02 | 10.73 / 12.64 | 11.50 / 1.46 | 5,888,616 | 20.66 | 0.7727 | 17.18 |
| A48 | 23.74 / 12.68 | 10.73 / 12.64 | 10.88 / 2.08 | 6,115,128 | 20.87 | 0.7809 | 18.05 |
| A56 | 16.49 | 12.06 / 14.21 | 10.95 / 3.60 | 6,974,813 | 20.88 | 0.7783 | 17.95 |
| U64 | 20.39 | 13.39 / 15.38 | 11.48 / 4.22 | 7,349,518 | 20.76 | 0.7759 | 17.30 |
| A64 | 20.60 | 13.39 / 15.38 | 10.92 / 4.80 | 7,714,110 | 20.81 | 0.7770 | 18.03 |
| A72 | 26.65 | 14.72 / 17.20 | 10.74 / 6.77 | 8,380,331 | 20.67 | 0.7739 | 17.85 |
| U80 | 34.10 | 16.05 / 18.62 | 11.41 / 7.58 | 8,638,888 | 20.81 | 0.7753 | 17.60 |
| A80 | 35.21 | 16.05 / 18.62 | 10.79 / 8.14 | 9,039,165 | 20.75 | 0.7753 | 17.81 |
| A88 | 189.64 | 17.38 / 20.56 | 10.96 / 9.97 | 9,506,614 | 20.77 | 0.7756 | 17.73 |
| A94 | 222.41 | 18.38 / 21.54 | 11.33 / 10.70 | 9,721,675 | 20.78 | 0.7754 | 17.79 |
| X120 | 485.92 | 22.70 / 26.80 | 11.52 / 15.75 | 11,626,706 | 20.74 | 0.7737 | 18.08 |
| X144 | 1660.43 | 26.69 / 31.54 | 11.41 / 20.55 | 13,348,515 | 20.60 | 0.7709 | 18.01 |

**Timing.** The wall-clock timer covers the model call with synchronization at both boundaries. It excludes video decoding, selection, loading weights, writing the model, evaluation and mobile packaging. Slash-separated durations show individual runs. Model loading and run order varied. Do not infer a speed ranking from small differences.

**Memory.** The two PyTorch peaks measure live tensor allocations and allocator reservations. The next two columns show per-process Windows GPU memory counters sampled about every 120 ms. Each column uses its own peak across trials. The peaks can occur at different times. Do not sum them. Windows shared GPU memory uses system RAM. A completed run with more than 12 GiB allocated depends on that fallback. These measurements apply to the local AnySplat checkout with the Windows inference changes and the native PyTorch allocator.

## What changes in the images

The following examples show both directions of change. At 13.15 s the reflected light strips and screen divider come through more clearly in A48. At 7.15 s the desk edges and objects on the desks are still soft, and U31 scores higher. The first example is the largest A48 PSNR gain over U31. The second illustrates an earlier view down the aisle. Use the 45-view scores to judge typical performance.

| Held-out photo | U31 | A48 | X120 |
| --- | --- | --- | --- |
| ![Board and display](../samples/frame-sweep/reference-38.jpg) | ![U31 board](../samples/frame-sweep/u31-38.jpg) | ![A48 board](../samples/frame-sweep/a48-38.jpg) | ![X120 board](../samples/frame-sweep/x120-38.jpg) |
| 13.15 s · source 394 | 18.20 dB | 20.49 dB | 20.00 dB |
| ![Classroom desks](../samples/frame-sweep/reference-20.jpg) | ![U31 desks](../samples/frame-sweep/u31-20.jpg) | ![A48 desks](../samples/frame-sweep/a48-20.jpg) | ![X120 desks](../samples/frame-sweep/x120-20.jpg) |
| 7.15 s · source 214 | 22.83 dB | 22.19 dB | 21.34 dB |

A48 exceeded U31 on 26 of 45 timestamps for PSNR and 25 for SSIM. Over the first 29 images before 10 s, A48 averaged 21.98 dB against 22.17 for U31. Over the last 16 it averaged 18.86 against 18.10. Around 12.15 s all three reconstructions still smear the lectern cables. Higher frame counts left this failure visible.

### Same frame count, different selection

| Views | Uniform PSNR | Adaptive PSNR | Uniform SSIM | Adaptive SSIM | Adaptive wins out of 45, PSNR / SSIM |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 31 | 20.72 | 20.50 | 0.7724 | 0.7641 | 14 / 9 |
| 48 | 20.66 | 20.87 | 0.7727 | 0.7809 | 25 / 25 |
| 64 | 20.76 | 20.81 | 0.7759 | 0.7770 | 23 / 19 |
| 80 | 20.81 | 20.75 | 0.7753 | 0.7753 | 20 / 22 |

The clearest paired improvement came at 48 views. The selector raised average PSNR by 0.21 dB and SSIM by 0.0082. A31 tracked features better than U31 yet lost on both image metrics. At 80 views the SSIM means agree to four decimals. Tracking alone is an unreliable stopping rule for this clip.

### Same two neighboring input images

A denser sequence places model inputs closer to the evaluation photographs. To reduce this advantage, compare only timestamps where the immediately preceding and following input frame IDs are identical across the indicated reconstructions. The pose estimates can still differ.

- On 20 matched timestamps, A64 averaged 19.75 dB and 0.7382 SSIM, A80 averaged 19.52 dB and 0.7297 SSIM and A94 averaged 19.51 dB and 0.7281 SSIM.
- On 24 matched timestamps, A80 averaged 20.40 dB and 0.7521 SSIM, A94 averaged 20.35 dB and 0.7508 SSIM and X120 averaged 20.32 dB and 0.7478 SSIM.
- On 15 matched timestamps, A94 averaged 20.16 dB and 0.7608 SSIM, X120 averaged 20.14 dB and 0.7570 SSIM and X144 averaged 20.07 dB and 0.7530 SSIM.

## Method and limits

- **U** uses uniform selection. U31 matches the production 2 fps samples. Larger uniform controls round evenly spaced indices over the 94 candidates, including both endpoints.
- **A** uses the [K4 dynamic program](../docs/EXPERIMENT_DESIGN.md) independently at each fixed count. The 94 candidates come from FFmpeg at 6 fps. A94 uses the entire pool. This sweep tests inputs to the proposed K5 policy. It does not run an automatic count selector.
- **X** keeps all 94 images and adds native source frames near the midpoints of evenly distributed gaps. All 47 frames from the evaluation stream are excluded. This changes the sampling policy above 94.
- **References** come from a separate 3 fps extraction of the same video. Decoded frame checksums identify original indices and presentation timestamps. All 47 source IDs are disjoint from the 6 fps pool. Dropping the first and last timestamps avoids extrapolating any camera. The remaining 45 span 0.490–15.147 seconds. The input and reference JPEGs match their corresponding native-rate extractions byte for byte.
- **Cameras** use each reconstruction's predictions at the selected source timestamps. Rotations use spherical linear interpolation, camera centers and normalized intrinsics use linear interpolation. The rendered view uses the inverse camera-to-world matrix and intrinsics converted to pixels. The reference uses the model's center crop and resize.
- **Rendering** uses the full unpruned Gaussians before file export, the DC color band, model rotations in wxyz order and linear opacities. gsplat 1.4.0 uses classic rasterization, a black background, `packed=False`, near plane `1e-10` and radius clip 0.1. RGB values are clamped to [0, 1]. PSNR and SSIM use floating-point images before preview JPEG encoding. SSIM uses Gaussian weights with σ = 1.5, population covariance and channel averaging. Reported means weight all test images equally.
- **Scope** covers reconstruction plus camera interpolation along one recorded path. Motion, timing, view-dependent reflections and camera errors all affect these scores. The study has no independently calibrated poses, metric depth reference or separate scenes. It cannot establish absolute geometry accuracy, mobile performance after simplification or a hardware limit for arbitrary videos.

## Replay

Run in the project's configured inference environment with local weights, the same patched AnySplat checkout and a working gsplat CUDA build. The local run used AnySplat base `5f5e208` with Windows inference edits, Python 3.12.4, PyTorch 2.11.0+cu128, NumPy 2.1.3, SciPy 1.13.1, scikit-image 0.26.0, Pillow 10.3.0 and imageio-ffmpeg 0.8.2. The script checks the clip fingerprint, uses recorded source indices and writes per-view previews and scores. It bypasses the service's 2 fps extraction and default 31-view limit. Use a new output folder for repeated runs.

~~~powershell
$clip = (Get-ChildItem -Path assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
.\envs\anysplat\Scripts\python.exe scripts/replay_frame_sweep.py $clip u31 a48 a64 a80 --out outputs/frame-replay
~~~

The [JSON file](frame-sweep.json) uses zero-based source indices. The PSNR and SSIM arrays follow `test_source_and_seconds` in order. The replay script records PyTorch peaks. To repeat the Windows-specific readings, sample `Dedicated Usage` and `Shared Usage` under `GPU Process Memory` for the inference PID during each forward pass. The original service defaults and trained weights are unchanged.

An independent A48 replay produced the same 6,115,128 Gaussians and matched every recorded score within 0.00002 dB for PSNR and 0.000001 for SSIM. It took 11.70 s for the forward call. This verification run did not record the Windows counters and is separate from the table.
