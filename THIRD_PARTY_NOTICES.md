# Third-Party Notices

This repository contains original scripts and documentation for the course project
`project6-anysplat`. It does **not** redistribute model weights or the upstream
AnySplat source tree; those are downloaded by scripts.

## AnySplat

- Project: **AnySplat: Feed-forward 3D Gaussian Splatting from Unconstrained Views**
- Authors: Lihan Jiang, Yucheng Mao, Linning Xu, Tao Lu, Kerui Ren, Yichen Jin,
  Xudong Xu, Mulin Yu, Jiangmiao Pang, Feng Zhao, Dahua Lin, Bo Dai
- Venue: ACM Transactions on Graphics (TOG), 44(6), 2025 / SIGGRAPH Asia 2025
- Paper: https://arxiv.org/abs/2505.23716
- Code: https://github.com/InternRobotics/AnySplat
- Weights: https://huggingface.co/lhjiang/anysplat
- License: **MIT** (see the upstream `LICENSE`; copyright Lihan Jiang and Yucheng Mao).
  The small patch in `patches/` is derived from this MIT-licensed code.

## VGGT

- Project: **VGGT: Visual Geometry Grounded Transformer**
- Authors: Jianyuan Wang, Minghao Chen, Nikita Karaev, Andrea Vedaldi,
  Christian Rupprecht, David Novotny
- Venue: CVPR 2025 (Best Paper)
- Paper: https://arxiv.org/abs/2503.11651
- Code: https://github.com/facebookresearch/vggt
- Weights: https://huggingface.co/facebook/VGGT-1B
- License of VGGT-1B weights: **CC-BY-NC-4.0** (non-commercial; see the model card).
  The weights are **not** included here; `scripts/download_weights.sh` downloads
  them from Hugging Face. Do not redistribute them in a way inconsistent with
  that license.

## 3D Gaussian Splatting (original)

- Project: **3D Gaussian Splatting for Real-Time Radiance Field Rendering**
- Authors: Bernhard Kerbl, Georgios Kopanas, Thomas Leimkühler, George Drettakis
- Venue: ACM Transactions on Graphics, 42(4), 2023
- Paper: https://arxiv.org/abs/2308.04079
- Code: https://github.com/graphdeco-inria/gaussian-splatting
- License: research/non-commercial license; see the upstream `LICENSE.md`. This
  repository only uses the 3DGS representation and its open-source CUDA
  rasterizer (`gsplat`), not the original viewer/trainer.

## gsplat

- Project: **gsplat**, the open-source 3D Gaussian Splatting library
- Code: https://github.com/nerfstudio-project/gsplat
- License: **Apache-2.0**.
- Used for the CUDA rasterization and for the inference/rendering path.

## CroCo / curope

- Project: **CroCo: Self-Supervised Pre-training for 3D Vision Tasks by Cross-View Completion**
- Authors: Philippe Weinzaepfel et al., NeurIPS 2022
- Paper: https://arxiv.org/abs/2210.10716
- The `curope` CUDA extension under the AnySplat source tree is derived from
  CroCo; its source headers state **CC BY-NC-SA 4.0** (non-commercial).
  It is compiled from the cloned AnySplat source; it is not vendored here.

## Training datasets used by the pretrained model

The AnySplat weights were trained on data including:

- **CO3Dv2** — https://arxiv.org/abs/2109.00512
- **DL3DV-10K** — https://arxiv.org/abs/2312.16256
- **ScanNet++** — https://arxiv.org/abs/2308.11417

The datasets themselves are not redistributed in this repository.

## Other Python dependencies

`requirements.txt` and `scripts/setup_env.sh` install packages such as PyTorch,
torchvision, xformers, torch_scatter, lightning, numpy, OpenCV, etc.
These retain their own licenses; see each project's distribution. The main
third-party model/code licenses that matter for this project are listed above.

## Mobile viewer

The Vue client uses [SuperSplat Viewer](https://github.com/playcanvas/supersplat-viewer)
and [PlayCanvas](https://github.com/playcanvas/engine) for rendering. Both use
the MIT license. The two classroom SOG files were prepared separately with
[SplatTransform](https://github.com/playcanvas/splat-transform).

The interface uses [Lucide](https://lucide.dev/) icons (ISC and MIT) and
[Manrope](https://github.com/googlefonts/manrope) (SIL Open Font License 1.1).
See `web/package-lock.json` for dependency versions. The production build
includes third-party license texts in `dist/licenses.md`.
