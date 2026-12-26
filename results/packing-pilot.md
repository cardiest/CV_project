# Reducing two-profile packing time

[Frozen reconstructions and reference views](quality-vs-2fps.md) · [Measurements](packing-pilot.json) · [Replay script](../scripts/packing_pilot.py)

**Share the adaptive merge work before the profiles diverge.** On these two reconstructions this saved about 45% of combined packing time. All four resulting PLYs matched the original files byte for byte. All four SOG archives had identical uncompressed entries, including metadata and textures. ZIP timestamps can change the outer SHA-256. The main saving comes after Lite is available.

## Where the original worker spent time

The [worker](../server/pipeline.py) calls [prepare.py](../server/prepare.py) once to check finite values, convert linear opacity to logits, fix quaternion order and choose the initial camera. At the time of this comparison it ran two independent adaptive decimations on the canonical PLY. The [current packer](../scripts/gaussian_packing.py) now shares the common generations by default. For each tier it encodes SOG v3 on the CPU, verifies the archive and publishes a digest. Lite becomes usable before Quality.

| Recent local API job | Gaussians | Lite merge | Lite encode | Quality merge | Quality encode | Combined |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Classroom, 47 inputs | 5,869,650 | 61.422 | 0.645 | 57.793 | 1.357 | 121.217 |
| Indoor, 54 inputs | 7,080,361 | 73.221 | 0.656 | 68.464 | 1.350 | 143.691 |

Times are seconds reported by SplatTransform 3.13.1. Merging accounted for over 98% in both jobs. The first two rounds of local merge planning alone took 29.950 + 17.077 s for classroom Lite and 29.929 + 17.150 s for classroom Quality. These stages include neighbor search, updating merge costs and selecting compatible groups. Work overlaps within a round, so its internal task timers cannot be added as wall time.

## The shared intermediate

The installed adaptive decimator requests `max(target, ceil(N / 2))` splats per generation. For both clips the first two generations have the same requested counts for 250,000 and 1,000,000 outputs. Preserve this intermediate as an unquantized PLY and run the two remaining branches independently. Preserve the `opacity_linear` field, including values above one. Do not run the original AnySplat conversion again on an intermediate.

| Clip | Input | First round | Shared PLY | Lite branch | Quality branch |
| --- | ---: | ---: | ---: | ---: | ---: |
| Classroom | 5,869,650 | 2,934,825 | 1,467,413 | 733,707 → 366,854 → 250,000 | 1,000,000 |
| Indoor | 7,080,361 | 3,540,181 | 1,770,091 | 885,046 → 442,523 → 250,000 | 1,000,000 |

For another scene, stop before the next halving would undershoot the larger budget. If no full round can be shared, skip this step. These counts assume each round removes the requested number. A stalled generation, a new library version, a different adapter or a different block budget could change the partitioning and floating-point results. Check the logs and payloads on new workloads. Keep the original PLY until both tiers finish so that an intermediate failure can fall back to independent packing.

## Paired experiment

Use the original [quality pilot](quality-vs-2fps.md) as the paired baseline. It kept the canonical PLY, both final PLYs, SOGs and poses for each clip. This separates the packing experiment from variation across inference runs. The API timings above come from separate jobs and are shown only to locate the bottleneck.

- **Base** runs the worker's independent merges.
- **Shared** reuses the two complete adaptive generations described above.
- **Uniform** uses SplatTransform's `--decimate` for the shared generations, then `--decimate-adaptive` on both branches. This changes the spatial allocation of merges. All methods use the same input frames.
- **Prune** ranks splats by linear opacity times the product of linear scales raised to 0.3. This G2 prefilter retains 4,194,304 rows in source order so the first halving reaches the installed default block size of 2,097,152. It then follows Shared. This removes 28.5% and 40.8% of the inputs respectively. This is an experimental cutoff specific to these large models.

### Time to Lite and to both profiles

| Clip | Route | Lite ready (s) | Both ready (s) | Combined time saved |
| --- | --- | ---: | ---: | ---: |
| Classroom | Base | 65.29 | 122.99 | — |
| Classroom | Shared | 63.07 | 68.47 | 44.3% |
| Classroom | Uniform | 29.69 | 35.22 | 71.4% |
| Classroom | Prune | 39.56 | 43.46 | 64.7% |
| Indoor | Base | 78.57 | 148.18 | — |
| Indoor | Shared | 73.82 | 80.43 | 45.7% |
| Indoor | Uniform | 35.08 | 41.75 | 71.8% |
| Indoor | Prune | 38.63 | 42.58 | 71.3% |

These are cumulative SplatTransform times starting at the canonical PLY. Prune also includes Python selection and PLY writing (0.72 and 0.75 s). Each total includes SOG encoding and excludes subprocess launch, verification, camera preparation, network and evaluation. Time to Lite is the sum through its encoding. The paired baseline uses archived CLI timers on the same PLYs. The JSON also records new wall times including process startup and archive checks. Shared took 69.28 and 81.67 s by that measure.

Shared reduces the additional packing time after Lite from 57.71 to 5.40 s in the classroom and from 69.61 to 6.61 s indoors. It adds an intermediate PLY write and read before Lite. Small differences in the first delivery time are within run-to-run variation. The main benefits are earlier Quality availability and freeing the single worker for the next job.

Repeating Shared took 68.10 and 81.23 s of wall time including startup and archive checks. The repeat again matched every baseline PLY and every SOG entry byte for byte. Uniform and Prune were each run once per clip.

### Reconstruction quality

Decode all 12 experimental SOGs. Compare the resulting renders at the original interpolated cameras with 45 classroom and 34 indoor held-out photographs. Values below are changes from Base at the same final Gaussian count. P10 is the difference of the two PSNR tenth percentiles. Worst is the minimum of the per-view PSNR changes.

| Clip | Route | Profile | Mean Δ PSNR (dB) | Mean Δ SSIM | Δ P10 (dB) | Worst (dB) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Both | Shared | Both | 0 | 0 | 0 | 0 |
| Classroom | Uniform | Lite | −0.120 | −0.0077 | −0.055 | −0.322 |
| Classroom | Uniform | Quality | −0.419 | +0.0005 | −0.188 | −1.047 |
| Indoor | Uniform | Lite | −0.018 | −0.0034 | −0.078 | −0.474 |
| Indoor | Uniform | Quality | −0.010 | +0.0057 | −0.033 | −0.617 |
| Classroom | Prune | Lite | −2.947 | −0.0549 | −4.719 | −6.503 |
| Classroom | Prune | Quality | −2.802 | −0.0427 | −4.898 | −6.634 |
| Indoor | Prune | Lite | −3.841 | −0.0748 | −6.232 | −6.933 |
| Indoor | Prune | Quality | −3.404 | −0.0538 | −6.162 | −7.158 |

**Why the aggressive prefilter fails here.** Small 3D volume can give a thin surface a low rank even at high opacity. Prune removed 29,217 classroom and 307,717 indoor Gaussians with linear opacity above 0.1. At 8.822 s indoors, the shelf rails and the surface behind them turn black in places. Many faint contributions can also accumulate. At the conservative end, a simple opacity cutoff below 1/255 would discard only 0.87% and 1.02% of the two inputs. These counts alone give no assurance that subsequent merges preserve the image.

**Rollout.** Shared was subsequently tested through the local API and integrated into the worker. Keep Lite-first publication, retain the original PLY for recovery, and test a broader range of counts and scenes before rollout. Uniform is a possible latency experiment when small losses are acceptable. The observed losses rule out this specific G2 cutoff for the current goal. A follow-up pruning study should protect thin surfaces using projected footprint and multi-view visibility, include the cost of computing those signals and compare final decoded outputs against Shared. Two video trajectories do not establish a universal quality guarantee.

## Reproduction

From the repository root, use the same environment as the quality pilot. Supply a completed pilot group with its canonical PLY, poses, scores and reference packages. Use a fresh directory for each new packing run. Pass the original video for evaluation. Run all timed jobs sequentially before rendering.

~~~powershell
$python = '.\envs\anysplat\Scripts\python.exe'
$source = 'outputs/quality-vs-2fps/classroom/adaptive'
$clip = (Get-ChildItem assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
& $python scripts/packing_pilot.py $source --out outputs/packing-repeat
& $python scripts/packing_pilot.py $source --out outputs/packing-repeat --evaluate $clip
~~~

Repeat with the indoor group and the upload matching its SHA-256. The script writes CLI logs, process wall times, checksums, per-view scores and previews outside version control. The original experiment reused the recorded Base logs. To run only the three alternatives, append `--methods shared uniform prune` to both commands. Running this experiment does not modify the service.
