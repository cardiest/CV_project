# Sharing Gaussian merges and testing compensated thinning

[Worker](../scripts/gaussian_packing.py) · [Offline sampler](../scripts/resampling_pilot.py) · [Measurements](shared-packing.json) · [Earlier packing study](packing-pilot.md)

## Worker integration

The worker now shares the complete adaptive merge rounds that Lite and Quality have in common. This is a scheduling optimization. The scoring rule and final budgets of SplatTransform 3.13.1 remain unchanged. The optional thinning methods below run offline only.

The local API accepted both videos, ran the GPU worker, published a downloadable Lite asset at revision 1, then served both assets at revision 2. Each download matched its manifest. Both jobs retained the input and cleaned their temporary workspace. A separate small-model check passed 20,000 Gaussians through the real SOG encoder and produced one Lite file.

| Clip | Inputs | Shared PLY | Independent Lite / both (s) | Shared Lite / both (s) | Total saving |
| --- | ---: | ---: | ---: | ---: | ---: |
| Classroom | 5,869,650 | 1,467,413 | 88.14 / 170.74 | 87.69 / 95.75 | 43.9% |
| Indoor | 7,080,361 | 1,770,091 | 81.23 / 158.25 | 75.33 / 82.34 | 48.0% |

Each API job was paired with an independent replay of both old branches using **that job's canonical PLY**. The PLYs from fresh inference differed from those in the earlier experiment. Comparing two different reconstructions would confound inference and packing. On identical inputs all four final PLYs and all members of the four SOG archives matched byte for byte, excluding ZIP container metadata. Future scenes, devices and library versions may produce different results.

These are single-run cumulative wall timings after canonicalization, including startup and archive validation. The worker records each profile before its own digest and publication. The standalone replay includes its digest. Extraction, reconstruction, camera preparation, transfer and viewer startup are excluded. Timing varied between runs. The observed Lite-to-Quality gaps in the API were 7.99 s in the classroom and 6.93 s indoors.

## Remaining bottleneck

Producing the common PLY cost 75.14 s and 64.82 s, respectively 78.5% and 78.7% of the total. Local merge planning alone consumed 41.82 + 22.22 s and 36.90 + 19.07 s. Even perfect elimination of the final encoding step would leave most of this latency intact. A useful new algorithm has to reduce the work **before Lite becomes available**.

## Offline experiment

The [old volume-based cutoff](packing-pilot.md) removed many faint or thin splats that jointly contributed to surfaces. Test whether sampling and compensating retained opacity can better preserve those surfaces. Use the frozen 47-view and 54-view reconstructions from the [quality study](quality-vs-2fps.md). The comparison for this section is the earlier Shared route on those exact PLYs. Its output payloads matched the original quality study. Use the same 45 and 34 held-out photographs, poses, 448 × 448 renderer and 250k / 1M outputs.

1. Choose a pre-merge budget of 2,097,152 or 4,194,304. On this installation the former fits a single default block, and the latter reaches it after one complete halving. The actual block limit can depend on the device and available memory.
2. Compute the inclusion probability `p_i = clip(c × alpha_i × w_i, alpha_i, 1)`. Solve for `c` by bisection so that the probabilities sum to the requested budget. Reject budgets below the total opacity. **Alpha** sets every weight to one. **Projected** increases the weight of potentially large footprints.
3. Draw one random offset in [0, 1) and keep rows where the floor of the cumulative probability plus the offset increases. This systematic sample preserves source order and has the specified size. The offset uses seed 42.
4. Replace the retained linear opacity by `alpha_i / p_i`. The lower bound on probability keeps this ratio at most one. Convert back to a finite logit and keep position, rotation, scale and color unchanged. Apply Shared, encode both SOGs, then decode and evaluate them.

For Projected, take eight evenly spaced input cameras. For each splat, find the largest ratio of focal length in pixels to positive depth among cameras whose image contains the splat center. Multiply this ratio by the geometric mean of the two longest linear scales to estimate a radius `r`. Use `w = min(4, sqrt(1 + r²))`. Unseen centers get weight one. This is a footprint proxy. It omits occlusion, orientation and the exact projected covariance.

The per-splat expected retained opacity before clipping is `p_i × alpha_i / p_i = alpha_i`. Systematic samples are correlated. Transparency compositing, depth ordering, later merges and quantization are nonlinear, so this identity does not guarantee image fidelity.

## Speed and image quality

Each pair is Lite / Quality. Times include sampling, intermediate writes, process startup, merge, encoding and checks. The second time is cumulative. Changes are against the frozen Shared packages on each clip, with wall times of **63.56 / 69.28 s** for the classroom and **74.73 / 81.67 s** indoors. These are separate from the new API jobs above. The PSNR columns use dB. P10 compares tenth percentiles. Worst is the smallest per-view change.

| Clip | Weight | Pre-merge count | Time (s) | Mean Δ PSNR | Mean Δ SSIM | Δ P10 | Worst Δ PSNR |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom | Alpha | 4,194,304 | 44.90 / 49.04 | +0.198 / +0.252 | +0.0008 / +0.0023 | +0.015 / +0.142 | -0.213 / -0.052 |
| Classroom | Projected | 4,194,304 | 50.34 / 55.73 | +0.275 / +0.307 | +0.0037 / +0.0048 | +0.111 / +0.187 | -0.067 / +0.041 |
| Classroom | Alpha | 2,097,152 | 15.78 / 21.04 | +0.408 / +0.355 | -0.0418 / -0.0340 | +0.018 / +0.004 | -0.711 / -0.327 |
| Classroom | Projected | 2,097,152 | 18.60 / 23.45 | +0.485 / +0.417 | -0.0260 / -0.0226 | +0.097 / +0.077 | -0.564 / -0.150 |
| Indoor | Alpha | 4,194,304 | 44.72 / 48.93 | -0.064 / +0.047 | -0.0147 / -0.0151 | -0.112 / +0.233 | -0.454 / -0.412 |
| Indoor | Projected | 4,194,304 | 56.83 / 60.92 | +0.008 / +0.125 | -0.0088 / -0.0089 | +0.030 / +0.370 | -0.307 / -0.301 |
| Indoor | Alpha | 2,097,152 | 15.89 / 20.05 | -0.395 / -0.187 | -0.0807 / -0.0843 | -0.680 / -0.222 | -1.525 / -1.279 |
| Indoor | Projected | 2,097,152 | 18.37 / 22.49 | -0.162 / +0.009 | -0.0561 / -0.0637 | -0.270 / +0.078 | -1.056 / -0.931 |

**The 4,194,304-row Projected variant warrants further study.** Relative to the frozen Shared runs, both tiers finished 19.6% sooner in the classroom and 25.4% sooner indoors. Quality PSNR increased in all 45 classroom views but only 16 of 34 indoor views. The latter's mean rose by 0.125 dB while mean SSIM fell by 0.0089. At 8.822 s indoors, the black gaps in the previous volume-cutoff experiment largely disappeared, though the edges of the shelf looked grainier than Shared. The new test changes both selection and opacity, so that comparison cannot attribute the recovery to compensation alone.

**The 2,097,152-row variants prioritize speed.** Despite a close match in total linear opacity, the indoor SSIM losses reached 0.0843. Global opacity is an inadequate check on local appearance. Projected improved mean PSNR and SSIM over Alpha at every matched count and profile in these runs. Its prefilter took 4.2–7.1 s including pose loading and the first PyTorch import, versus 1.3–1.8 s for Alpha.

**Next test.** Keep the production route unchanged. Test spatially stratified sampling on thin edges, using per-tile projected opacity before and after sampling in the input cameras. Restore locally underrepresented splats and take the same number back from redundant regions. Compare compensated and uncompensated renders on the exact same masks. Track both the worst regions and the extra computation. Use additional clips, seeds and repeated interleaved trials before changing defaults.

These are single runs per variant, two previously studied scenes and one seed. Clock speed, process startup and background load affect the timing. Render scores use floating point before JPEG encoding. They cover 632 renders across 16 SOG files and 79 distinct held-out photos on the original trajectories. Generalization, independent geometric accuracy and phone latency remain untested.

## Reproduction

Use a completed quality-pilot group and its original video with the local inference environment and the server's pinned Node dependencies. The example covers the classroom. For the indoor group, supply the matching retained input. Keep timed packing runs sequential and finish packing before the evaluation pass.

~~~powershell
$python = '.\envs\anysplat\Scripts\python.exe'
$source = 'outputs/quality-vs-2fps/classroom/adaptive'
$video = (Get-ChildItem assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
foreach ($evaluate in @($false, $true)) {
    foreach ($budget in @(2097152, 4194304)) {
        foreach ($projected in @($false, $true)) {
            $options = @('--out', 'outputs/resampling-repeat', '--budget', "$budget")
            if ($projected) { $options += '--projected' }
            if ($evaluate) { $options += @('--evaluate', $video) }
            & $python scripts/resampling_pilot.py $source @options
        }
    }
}
~~~
