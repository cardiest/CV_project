# Selecting views with an 80-frame inference cap

[Experiment design](../docs/EXPERIMENT_DESIGN.md) · [New measurements](selection-pilot.json) · [Prior controls](frame-sweep.json) · [Offline selector](../scripts/selection_pilot.py)

**Recommendation for the next multi-scene study.** Compare automatic hybrid selection with fixed hybrid 48 and stratified quality 48. The automatic policy selected 47 views here. All 47 are present in the 48-view hybrid selection. One scene with two nearly identical paths gives little evidence about adapting the count across scenes.

## What the experiment separates

- **Count.** Keep the original placement rule A. Moving from the original tracking-based count of 33 to the activity-based count of 47 added 0.283 dB and 0.0116 SSIM on average.
- **Position.** With the count fixed at 47, adding the hybrid spacing penalty H improved mean PSNR over A by 0.029 dB. At 48, it added 0.059 dB. These gains are small. The hybrid lost 0.087 dB to A at 39.
- **Capacity.** H80 produced 8.96 million Gaussians versus 5.87 million for H47. It took 38.56 s versus 12.08 s for the model and scored 0.152 dB lower. The [earlier sweep](frame-sweep.md) motivated the operational cap. These times exclude decoding, selection, packaging and mobile display.

## Equal-count comparisons

Each cell gives mean PSNR in dB and SSIM across the same 45 withheld video images. U is uniform, A uses the original K4 optimization and H adds the mixed time and motion spacing penalty. U, A and H are compared within each row. The 33 and 47 rows correspond to count policies K5a and K5b. Rows 39 and 80 check resource choices. Rows 46 and 48 check sensitivity to rounding.

| Inputs | Uniform U | Adaptive A | Hybrid H | H forward (s) | H Gaussians |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 33 | 20.588 / 0.7726 | 20.610 / 0.7691 | 20.689 / 0.7697 | 6.25 | 4,456,009 |
| 39 | 20.691 / 0.7755 | 20.794 / 0.7753 | 20.707 / 0.7765 | 7.81 | 5,128,471 |
| 46 | 20.825 / 0.7785 | 20.878 / 0.7798 | 20.903 / 0.7824 | 10.19 | 5,754,113 |
| 47 | 20.702 / 0.7739 | 20.893 / 0.7807 | 20.923 / 0.7826 | 12.08 | 5,869,650 |
| 48 | 20.659 / 0.7727 | 20.868 / 0.7809 | 20.927 / 0.7827 | 13.14 | 5,966,788 |
| 80 | 20.811 / 0.7753 | 20.749 / 0.7753 | 20.771 / 0.7770 | 38.56 | 8,960,420 |

Two additional controls used 48 inputs. **Q48** divided the 94 candidates into 48 contiguous groups using NumPy `array_split` and chose the highest quality image per group. It reached **20.866 dB / 0.7806**. **M48** used evenly spaced targets on cumulative activity and reached **20.610 dB / 0.7734**. M48 and A48 both allocated 22 frames to the last part of the video from 10 seconds onward. M48 left a maximum gap of 0.83 s versus 0.67 s for A48 and 0.50 s for H48.

**Where the difference comes from.** Relative to A48, H48 moved two slots to the first 10 seconds. Mean PSNR rose from 21.98 to 22.09 dB there and fell from 18.86 to 18.82 dB later. H48 beat A48 in 36/45 images for PSNR and 33/45 for SSIM. At the 33 timestamps with identical bracketing input IDs, H48 exceeded A48 by 0.074 dB on average. This subset reduces differences in interpolation distance. Each model still has its own estimated poses.

**How much selection costs.** A separate CPU measurement timed only scoring and selection on 94 predecoded 320 × 320 grayscale images. It used four OpenCV threads, one warm-up and three timed calls per method. Q48 includes computing Q and choosing bin maxima. M48 includes corner extraction and 93 adjacent pairs. Automatic H47 includes Q, corner extraction, 543 pairs, the count rule and one dynamic program. Timing varies with concurrent load.

| Selector | Three selection times (ms) | Median (ms) |
| --- | ---: | ---: |
| Q48 | 35.69 / 34.34 / 34.17 | 34.34 |
| M48 | 215.89 / 221.66 / 208.90 | 215.89 |
| H47 | 1010.40 / 1001.36 / 997.99 | 1001.36 |

## Scope and reproduction

The offline experiment used the same 15.61 s classroom video, frozen weights, 448 × 448 inference and [rendering protocol](frame-sweep.md#method-and-limits) as the prior sweep. It adds 13 reconstructions and 585 renders. All new source IDs belong to the original 6 fps pool. No inference input exceeds 80 views. The identifier `a94` in the selector retrieves the full candidate ID list from the prior manifest. The selector performs no reconstruction.

The [new JSON](selection-pilot.json) follows the [original timeline](frame-sweep.json) and the original order of test images. Each variant stores zero-based source indices, per-image scores, summary statistics, one synchronized forward time in seconds and PyTorch memory peaks in GiB. The first 29 test images precede 10 s and the remaining 16 follow it. New and prior timings were collected in separate runs. Do not treat small timing differences as a speed ranking.

Run from the repository root in the configured local environment. The first command after setting the paths regenerates the selection manifest on standard output and verifies the recorded U and A controls. The next command replays all new selections on the GPU. Use a fresh output folder.

~~~powershell
$clip = (Get-ChildItem -Path assets -Filter '*_raw.mp4' | Select-Object -First 1).FullName
$python = '.\envs\anysplat\Scripts\python.exe'
& $python scripts/selection_pilot.py $clip
& $python scripts/replay_frame_sweep.py $clip u33 h33 u47 a47 h47 q48 m48 h48 h80 u39 h39 u46 h46 --out outputs/placement-replay
~~~

The 40 px activity target and 0.35 spacing penalty were tried on a development clip already used to design the method. The scores combine pose interpolation and reconstruction errors. They do not establish generalization, statistically independent gains or phone performance. Freeze settings before the next study. Compare paired per-scene changes on slow, fast, low-texture and near-object clips, with each count policy evaluated under the same placement rule. Check the final Lite and Quality models and end-to-end time to first interaction before changing worker defaults.
