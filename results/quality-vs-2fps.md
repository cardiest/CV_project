# Reconstruction quality against the 2 fps worker

[Experiment design](../docs/EXPERIMENT_DESIGN.md) · [Per-view measurements](quality-vs-2fps.json) · [Source and replay](../scripts/quality_pilot.py)

**Adaptive selection improved both delivered profiles on both clips.** At equal final Gaussian counts the classroom gained 0.130 dB in Quality and 0.230 dB in Lite. The indoor desk clip gained 1.717 and 1.837 dB respectively. The classroom gains were concentrated in harder views. The indoor gains were more widespread. The [worker](../server/pipeline.py) has since adopted K5b + F. The scores below are from the offline comparison.

## What the comparisons test

- **2 fps** is the original worker's baseline K0. The classroom clip yields 31 inputs and the indoor clip yields 24. Extraction preserves the original FFmpeg sampling phase. The default 31-input limit does not discard any frames from either clip.
- **Adaptive** is K5b + F from the [previous ablation](density-pilot.md). It estimates the count from adjacent motion, scores quality, tracking and spatial coverage and penalizes irregular spacing on the combined time and motion curve. The maximum gap is three 6 fps candidate steps. The resulting 47 and 54 inputs are exactly the previously recorded hybrid selections. No tuning used the new packaged results.
- **Matched uniform** is the control for placement. It takes the same 47 or 54 inputs from the same 6 fps pool, rounding evenly spaced indices across both endpoints. Each comparison of adaptive with uniform holds the input count fixed. A change from 2 fps to matched uniform includes the new count, phase and endpoints.

## Final models and uncompressed controls

Each row compares the same test views for both methods. Mean PSNR and its tenth percentile (P10) are in dB. The two win counts give the number of views with higher PSNR and higher SSIM respectively. A positive P10 difference means the lower part of the score distribution improved. The images below the tenth percentile can differ across methods.

| Clip | Profile | PSNR, 2 fps → adaptive | Δ dB | SSIM, 2 fps → adaptive | Δ SSIM | Δ P10 | PSNR wins | SSIM wins | MB, 2 fps → adaptive |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom | Quality | 19.963 → 20.093 | +0.130 | 0.7126 → 0.7241 | +0.0115 | +0.800 | 23/45 | 32/45 | 11.82 → 12.03 |
| Classroom | Lite | 18.876 → 19.106 | +0.230 | 0.6672 → 0.6889 | +0.0216 | +0.875 | 25/45 | 35/45 | 3.09 → 3.10 |
| Classroom | Raw | 20.718 → 20.923 | +0.204 | 0.7724 → 0.7826 | +0.0102 | +0.724 | 31/45 | 34/45 | 276.86 → 399.14 |
| Indoor | Quality | 18.601 → 20.318 | +1.717 | 0.6177 → 0.7073 | +0.0896 | +2.197 | 30/34 | 27/34 | 11.68 → 12.11 |
| Indoor | Lite | 18.048 → 19.884 | +1.837 | 0.5660 → 0.6752 | +0.1092 | +2.458 | 31/34 | 30/34 | 3.07 → 3.11 |
| Indoor | Raw | 19.024 → 20.630 | +1.606 | 0.6750 → 0.7479 | +0.0729 | +1.846 | 29/34 | 31/34 | 245.87 → 481.46 |

The four compressed comparisons use exactly the same Gaussian budget within each row. The adaptive files are slightly larger, by about 7–37 kB for Lite and 215–426 kB for Quality. The raw PLY files grow substantially with the input count. All differences in the tables are computed before rounding.

## How much does placement contribute?

Subtract the matched uniform score from the adaptive score within each clip and profile. The two differences in the PSNR columns sum to the overall change apart from rounding. These are measured contrasts along one sequence of changes. They do not establish a unique causal decomposition.

| Clip | Profile | Inputs | Uniform PSNR / SSIM | 2 fps → uniform Δ dB | Uniform → adaptive Δ dB | Uniform → adaptive Δ SSIM | PSNR wins vs uniform |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom | Quality | 47 | 19.990 / 0.7199 | +0.027 | +0.103 | +0.0042 | 25/45 |
| Classroom | Lite | 47 | 19.052 / 0.6874 | +0.176 | +0.054 | +0.0015 | 22/45 |
| Classroom | Raw | 47 | 20.702 / 0.7739 | −0.016 | +0.220 | +0.0086 | 27/45 |
| Indoor | Quality | 54 | 19.507 / 0.6734 | +0.907 | +0.811 | +0.0339 | 22/34 |
| Indoor | Lite | 54 | 19.043 / 0.6387 | +0.995 | +0.841 | +0.0365 | 26/34 |
| Indoor | Raw | 54 | 19.985 / 0.7178 | +0.960 | +0.645 | +0.0301 | 17/34 |

At Quality, uniform 47 added just 0.027 dB over the classroom baseline. Adaptive placement added a further 0.103 dB. Indoors, uniform 54 added 0.907 dB and adaptive placement added 0.811 dB. Higher input counts alone cannot explain the measured gains. The classroom Lite difference between placements was small and the median paired PSNR change against uniform was negative (−0.054 dB).

**Sensitivity to a single large gain.** As a diagnostic, remove the one view with the largest PSNR gain from each paired comparison. Against 2 fps, the remaining mean gains are +0.088 and +0.193 dB in the classroom and +1.592 and +1.726 dB indoors (Quality, Lite). Against matched uniform they are +0.031 and −0.009 dB in the classroom and +0.494 and +0.526 dB indoors. The classroom evidence for placement alone is weak, especially in Lite. The main tables retain all views.

## What changes in the images

**Classroom, Quality.** The first 10 s lost 0.246 dB on average and the later segment gained 0.812 dB. The largest PSNR gain occurred at 13.149 s. The cabinet doors below the black screen show less ghosting and the score rises from 17.88 to 19.87 dB. At 1.823 s the wall panels score 21.64 dB versus 22.89 dB for the baseline. Only 23 of 45 views improve in PSNR, while 32 improve in SSIM. Reporting the mean together with the distribution avoids implying a gain at every viewpoint.

**Indoor desk, Quality.** Mean PSNR rose by 0.858 dB in the first 6 s and 2.577 dB later. At 11.488 s the monitor, shelf and desk mat align more closely with the photograph. This was the largest gain, from 14.92 to 20.78 dB. Small lettering remains blurred. At 4.158 s the score fell from 22.64 to 22.20 dB. The median paired gain across all 34 views was 1.748 dB.

## Related ablations

The two explicit quota variants from the [density study](density-pilot.md) were also compared against K0 using the existing **uncompressed** scores. D allocates whole slots per second and C uses continuous cumulative targets. D changed mean PSNR by −0.0002 dB in the classroom and by +1.612 dB indoors. C changed it by −0.020 and +1.541 dB respectively. The primary comparison uses the previously recommended F policy throughout. The results do not establish that either additional quota improves both scenes consistently.

## Protocol and limits

1. Use the [classroom](frame-sweep.json) and [indoor](indoor-pilot.json) source splits with 45 and 34 held-out real images. Match each source by SHA-256. Verify the original 2 fps extraction against native-rate JPEGs byte for byte. The 6 fps candidate sets exclude every test image. Recompute F and U and verify their exact source indices.
2. Reconstruct all six inputs with frozen AnySplat and VGGT weights at 448 × 448. Use [the worker's PLY preparation](../server/prepare.py) and SplatTransform 3.13.1. Generate Lite and Quality **independently** from each canonical model with `--decimate-adaptive`, targeting 250,000 and 1,000,000 Gaussians. Encode with the worker's CPU SOG v3 settings, check each archive and decode it back to PLY for evaluation. The file-size table uses decimal MB.
3. Interpolate each reconstruction's predicted cameras at identical held-out timestamps. Use the same cameras for all three versions of that reconstruction. Follow the [gsplat protocol](frame-sweep.md#method-and-limits) for RGB rendering and compute scores on floating-point pixels before JPEG encoding. The comparisons cover six reconstructions, twelve SOG files and 711 renders across three model versions.
4. Compare each clip separately. These are two previously studied videos, with correlated test images sampled on the same recorded trajectories. The measurements include camera interpolation, pose error, reflections and scene motion. They describe decoded model quality in the local renderer. They do not measure the phone browser's exact pixels, independent geometry accuracy or performance on unseen scenes. Each package was built once.

## Service integration check

Both original clips passed through the local job API, GPU worker and both SOG
downloads. The worker delivered 47 classroom and 54 indoor frames to AnySplat.
All 101 input JPEGs matched the adaptive pilot inputs byte for byte. Each
download matched its own manifest digest. The packaged files differed from the
offline archives, so the four downloads were decoded and rendered against the
same 45 and 34 reference images using the saved pilot cameras. Across the four
clip/profile pairs the largest absolute change in **mean** PSNR was below
0.0002 dB and in mean SSIM below 0.00003. This checks the integration on
the original clips without introducing new evaluation scenes.

## Reproduction

Run from the repository root with the local inference environment, model weights, working gsplat extension and the server's pinned Node dependencies. Use a new directory for each clip. The first command for each clip builds the models. The second evaluates them and writes the per-group scores and a scene summary. Run one reconstruction at a time. Only the reviewed numeric summaries are tracked.

~~~powershell
$python = '.\envs\anysplat\Scripts\python.exe'
$classroom = (Get-ChildItem assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
$split = Get-Content results/indoor-pilot.json -Raw | ConvertFrom-Json
$indoor = Get-ChildItem data/jobs -Recurse -Filter input.mp4 |
    Where-Object { (Get-FileHash -LiteralPath $_.FullName).Hash -eq $split.video_sha256 } |
    Select-Object -First 1 -ExpandProperty FullName
& $python scripts/quality_pilot.py $classroom --out outputs/quality-repeat/classroom
& $python scripts/quality_pilot.py $classroom --out outputs/quality-repeat/classroom --evaluate
& $python scripts/quality_pilot.py $indoor --out outputs/quality-repeat/indoor
& $python scripts/quality_pilot.py $indoor --out outputs/quality-repeat/indoor --evaluate
~~~
