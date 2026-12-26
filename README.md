# 选题 6 工程 README：从教室视频到 3D 高斯元（AnySplat）

> **课程**：计算机视觉（2026 秋）
> **选题**：6 — 3D Gaussian Splatting on Mobile Devices
> **指导学长**：李林飞（Linfei Li）
> **公网入口**　[https://3d.wyrnm.top](https://3d.wyrnm.top) 由本机 GPU 服务经 frp 提供。电脑开机联网且服务运行时可上传和重建。

## 本机启停服务

在项目根目录打开 **Windows PowerShell**，按需执行下表中的命令。

| 操作 | 命令 |
| --- | --- |
| 后台启动公网服务 | `.\deploy\Start-Public.ps1` |
| 停止公网服务 | `.\deploy\Start-Public.ps1 -Stop` |
| 前端改动后重新构建并启动 | `.\deploy\Start-Public.ps1 -Build` |

启动脚本会一并启动 frpc 和 Caddy。重启前先执行停止命令，等队列清空、服务退出。只改了后端时，正常启动即可。配置和日志位置见[公网部署说明](docs/PUBLIC_DEPLOYMENT.zh-CN.md)。

**仅在本机预览**时，运行 `.\envs\anysplat\Scripts\python.exe -m server.preview`，打开 [http://127.0.0.1:4173](http://127.0.0.1:4173)。在同一窗口按 `Ctrl+C` 停止。首次使用见[环境与构建说明](server/README.md#start)。

## 项目概览

> **当前状态**　[手机 Web 应用](web/README.md)已接入系统相机入口、选片预览、上传、任务进度和双档 3DGS 查看。桌面 Chrome 已实传教室视频并完成本机 GPU 重建。手机原生相机唤起和真机性能待验收。
> **创新点一 · 自适应关键帧选择**　[服务端](server/pipeline.py)默认以 6 fps 分析整段视频，按光流运动量确定输入数量，再结合清晰度、曝光、跟踪可靠性和画面覆盖，用[动态规划](scripts/frame_selection.py)选出最多 80 帧。预算允许时每连续 3 个候选至少保留 1 个。选帧实验固定后续压缩方式，在 100 万高斯预算下，教室和室内桌面的平均 PSNR 比原 2 fps 方案分别提高 0.130 和 1.717 dB。[实验设计](docs/EXPERIMENT_DESIGN.zh-CN.md) · [画质对照与局限](results/quality-vs-2fps.md)
>
> **创新点二 · 自适应高斯剪枝**　重建后，[剪枝算法](scripts/adaptive_pruning.py)利用输入视图的边缘和高斯投影大小估算预算，保护局部覆盖并补偿不透明度，再执行双档共享合并。固定重建的两轮离线对照中，相比原固定 419 万剪枝，教室和室内的双档压缩耗时分别缩短 12.0% 和 2.6%，两段视频的平均边缘误差均下降，教室 SSIM 略降。[服务端流程](server/README.md#adaptive-gaussian-pruning) · [剪枝实验与局限](results/adaptive-pruning.md)
> **设计文档**　[手机端架构](docs/MOBILE_ARCHITECTURE.zh-CN.md) · [项目总架构](docs/ARCHITECTURE.zh-CN.md) · [公网部署与数据清理](docs/PUBLIC_DEPLOYMENT.zh-CN.md) · [Mobile architecture](docs/MOBILE_ARCHITECTURE.md)
> **语言说明**：本文件为中文技术文档，课程最终提交的代码、注释、PPT 和报告需按页面要求使用英文。
> **安全说明**：本文件不包含任何 SSH 密码、密钥或 API token；所有路径均为工程路径。
>
> 下文用 `$WORKDIR` 表示本仓库根目录（即 `project6-anysplat/`）。在 Linux 下可先执行
> `export WORKDIR="$(pwd)"`。

## 仓库内容

本仓库只包含**我们自己的脚本和文档**，不包含第三方模型权重、原始视频或大型结果文件：

- `README.md`：本文件，链路、环境、结果与复现说明
- `scripts/`：克隆、环境、权重、抽帧、推理和显存测试脚本
- `patches/`：让 AnySplat 读取本地权重的两处小补丁
- `samples/`：预览图与渲染小视频（便于没有 GPU 的人直接查看）
- `results/metrics.json`：本次实测指标
- `requirements.txt` / `configs/paths.example.env`：依赖与路径示例

**不包含**：AnySplat / VGGT-1B 权重（约 8 GB）、原始教室视频、264 MB 的 PLY、
Python 环境、缓存和日志。它们由 `scripts/` 生成或另行提供。

### 快速开始

使用自适应选帧和自适应高斯剪枝请按[服务启动说明](server/README.md)运行。下方命令和教室示例保留原来的 2 fps 离线基线，方便复现实验。

```bash
cd project6-anysplat
export WORKDIR="$(pwd)"

bash scripts/clone_anysplat.sh      # 克隆 AnySplat + 应用本地路径补丁
bash scripts/setup_env.sh           # Python 3.10 + torch 2.2.0+cu121 + 依赖 + curope
bash scripts/download_weights.sh    # AnySplat + VGGT-1B

# 使用你自己的教室视频（示例运行使用了 空教室.mp4）
bash scripts/extract_frames.sh "/path/to/教室视频.mp4" "frames/classroom" 2
envs/anysplat/bin/python scripts/run_infer.py
bash scripts/run_official_inference.sh
```

更详细的环境说明见第 3 节；显存与分块推理见 4.3、4.4 节。

---

## 0. 一句话概括

> 用手机拍摄一段教室视频 → 抽帧得到 31 张图像 → AnySplat 做一次**免位姿、前馈**推理 → 直接输出约 406 万个 3D 高斯元（以及 31 个相机位姿）→ 导出 PLY → 用 gsplat 渲染出 `rgb.mp4` / `depth.mp4`。手机端方案使用 SplatTransform 生成分档 SOG，由 Vue 中的 SuperSplat Viewer 在本地渲染。

这里"高斯元"指一个**各向异性的 3D 高斯基元**：它有自己的位置、尺度、旋转、不透明度和球谐颜色；成千上万个这样的基元放在一起，就能表示一个 3D 场景。

---

## 1. 当前成果

| 项目 | 结果 |
| --- | --- |
| 输入视频 | `空教室.mp4`，15.61 s，Redmi K70 Pro，H.264，1080×1920（竖屏，元数据旋转 -90°），30.02 fps，约 20.6 Mbps |
| 抽帧 | 2 fps → **31 张** JPEG |
| 模型输入 | `[1, 31, 3, 448, 448]`，中心裁切的 448×448 方图 |
| 模型加载 | 约 **40.6 s**（AnySplat + VGGT-1B） |
| 前馈推理 | **3.68 s**（RTX 4080 SUPER 32 GB） |
| 逐像素高斯 | 6,221,824 个 |
| 体素化后高斯 | **4,062,946 个**（保留比例 0.653） |
| 显存峰值 | **13.25 GiB** |
| 导出 PLY | **276,280,745 字节**（约 264 MB） |
| 渲染视频 | `classroom_rgb.mp4` / `classroom_depth.mp4`，33 s，448×448，10 fps |
| 姿态文件 | `classroom_poses.pt`：`extrinsic (1,31,4,4)`、`intrinsic (1,31,3,3)` |

输出目录：

```text
$WORKDIR/outputs/
├── classroom_gaussians.ply     # 4,062,946 个高斯
├── classroom_poses.pt          # 31 帧的相机内外参
├── classroom_rgb.mp4           # 渲染的 RGB 视频
├── classroom_depth.mp4         # 渲染的深度视频
└── preview/rgb_*.jpg           # 抽取的预览帧
```

![渲染结果第 10 秒](samples/preview.jpg)

> 说明：这张图是官方 `inference.py` 在估计出的相机位姿之间插值渲染出的画面，不是实时交互截图。当前结果里桌椅、黑板、讲台都恢复出来了；窗户区域有一定的重影，原因是视频里有灯光/反光，且原始视频只走了一遍。

---

## 2. 从视频到高斯元的完整链路

### 2.1 总览图

```text
空教室.mp4 (15.61 s, 1080x1920)
      │
      │  ffmpeg -vf fps=2
      ▼
31 张 1080x1920 JPEG
      │
      │  AnySplat process_image:
      │    短边缩到 448 → 中心裁成 448x448 → 归一化到 [-1,1]
      ▼
[1, 31, 3, 448, 448] 图像张量
      │
      │  AnySplat 前向（免位姿）
      │    VGGT-1B aggregator + camera/point head + Gaussian head
      ▼
4,062,946 个 3D 高斯 + 31 个相机位姿
      │
      │  export_ply()
      ▼
classroom_gaussians.ply  (264 MB, 二进制 PLY)
      │
      │  gsplat 光栅化
      ▼
渲染图像 / 深度图 / rgb.mp4 / depth.mp4 / 3D 查看器
```

这条链路可以分成 5 步：

| 步骤 | 输入 | 输出 | 工具/位置 |
| --- | --- | --- | --- |
| 1. 视频采集 | 教室场景 | `.mp4` | 手机 |
| 2. 抽帧 | `.mp4` | 31 张 `.jpg` | ffmpeg |
| 3. 预处理 | 任意分辨率图像 | 448×448、[-1,1] 张量 | AnySplat `process_image` |
| 4. 前馈推理 | 多视图张量 | 高斯元 + 相机位姿 | AnySplat |
| 5. 导出/渲染 | 高斯元 | `.ply` / 图像 / 视频 | `export_ply` + gsplat / 查看器 |

### 2.2 Step 1：视频采集

当前使用的视频：

- 文件：`$WORKDIR/空教室.mp4`
- 时长：15.61 s
- 分辨率：1080×1920（竖屏；容器内存储为 1920×1080，带 -90° 旋转元数据）
- 帧率：30.02 fps
- 编码：H.264
- 码率：约 20.6 Mbps
- 大小：40.8 MB

拍摄要点（结合这次的经验）：

1. **用 1× 主摄**，不要用 0.5× 超广角；超广角边缘畸变会破坏几何一致性。
2. **锁定曝光和白平衡**；否则不同帧亮度不一致，会影响几何和颜色。
3. **走动拍摄，不要原地转圈**；纯旋转没有视差，三角化不可观。
4. 走位尽量覆盖教室四角和过道，相邻帧重叠 70–80%。
5. 拉窗帘或避开强光窗户；清场，避免走动的人。
6. 竖屏视频进入 AnySplat 后会被**中心裁成正方形**，上下各损失约 22% 画面；重点内容应放在画面中央。4:3 图像比 16:9 视频少裁掉一些。

### 2.3 Step 2：抽帧

```bash
ffmpeg -i "空教室.mp4" -vf fps=2 "frames/classroom/%04d.jpg"
```

本次使用 2 fps，15.61 s 得到 31 张。2 fps 是一个合理的起点：既保证重叠，又不会让视图数过多。AnySplat 一次前向可以吃数十个视图，本次 31 帧在 32 GB 显存上没有问题。

抽帧后文件名按 `0001.jpg` … `0031.jpg` 排序，推理脚本用文件名排序保证顺序一致。注意顺序不重要到"必须"，但同一场景的连续视图顺序会影响视觉上的动画插值。

### 2.4 Step 3：预处理（非常关键）

AnySplat 的 `src/utils/image.py` 中 `process_image` 的逻辑是：

```python
# 保持比例，把短边缩到 448
if width > height:
    new_height = 448
    new_width = int(width * (new_height / height))
else:
    new_width = 448
    new_height = int(height * (new_width / width))
img = img.resize((new_width, new_height))

# 中心裁成 448x448
left = (new_width - 448) // 2
top  = (new_height - 448) // 2
img = img.crop((left, top, left + 448, top + 448))

# [-1, 1]，然后 batch 成 [1, K, 3, 448, 448]
```

对本项目的影响：

- 竖屏 1080×1920 → 短边 1080 缩到 448 → 变成 448×796 → 中心裁 448×448；
- 只有中间的正方形区域进入模型；
- 模型输入张量形状固定为 `[1, 31, 3, 448, 448]`；
- 代码里最终把 `images` 从 `[-1,1]` 转回 `[0,1]` 后送入模型（`(images + 1) * 0.5`）。

### 2.5 Step 4：AnySplat 前向推理

AnySplat 的核心是一个**前馈（feed-forward）**模型：不需要 COLMAP，不需要相机标定，也不需要逐场景训练。给定多张未标定的图像，一次前向就输出 3D 高斯和相机位姿。

模型结构（按官方 README 与源码）：

1. **几何编码器**：Transformers 把多视图图像编码成高维特征。本项目加载了 **VGGT-1B** 的 aggregator（`models/vggt-1b`）作为几何编码器的一部分。
2. **三个解码头**：
   - `F_G`：预测每个像素的高斯参数（均值 μ、尺度 σ、旋转 r、不透明度 s、颜色 c）；
   - `F_D`：预测深度图 `D`；
   - `F_C`：预测相机位姿 `p`（内参 + 外参）。
3. **逐像素高斯**：每个输入像素构造一个 3D 高斯；
4. **Differentiable Voxelization**：把逐像素高斯体素化成更紧凑的高斯集合。本次从 **6,221,824** 个降到 **4,062,946** 个；
5. **渲染**：用 3DGS 光栅化渲染多视图 RGB 和深度图；
6. **训练监督**（这里只用于理解权重，推理不执行训练）：
   - RGB 重建损失；
   - 渲染深度、解码深度、相机位姿的几何损失；
   - 用预训练 **VGGT** 提供几何伪先验（pseudo-geometry priors）。

本次实际推理代码（`scripts/run_infer.py` 的核心）：

```python
model = AnySplat.from_pretrained("$WORKDIR/models/anysplat")
model = model.to("cuda").eval()

images = torch.stack(
    [process_image(p) for p in sorted(image_paths)], 0
).unsqueeze(0).to("cuda")            # [1, 31, 3, 448, 448]

with torch.no_grad():
    gaussians, pred_pose = model.inference((images + 1) * 0.5)

# gaussians: means / scales / rotations / harmonics / opacities
# pred_pose: {'extrinsic', 'intrinsic'}
```

实际运行日志（节选）：

```text
Loading weights from local directory
Loading weights from local directory
model loaded 40.59881234169006
n_frames 31
images (1, 31, 3, 448, 448) 44.86644172668457
scene scale: 1.036, pixel-wise num: 6221824, after voxelize: 4062946, voxelize ratio: 0.653
B: 1 V: 31 H: 448 W: 448
inference 3.679857015609741
gaussians means (1, 4062946, 3) opacities (1, 4062946)
saved .../outputs/classroom_gaussians.ply 276280745
pose keys ['extrinsic', 'intrinsic']
max_mem_GiB 13.25
```

其中：

- `Loading weights from local directory` 出现两次：一次是 AnySplat 权重，一次是内部加载 VGGT-1B；
- `scene scale: 1.036` 是模型输出的场景尺度因子（单目重建是相对尺度）；
- 4,062,946 个高斯的 `means` 形状为 `[1, 4062946, 3]`。

> **重要补充**：AnySplat 的 `EncoderAnySplat.__init__` 里会无条件执行
> `VGGT.from_pretrained("facebook/VGGT-1B")`。因此只下载 AnySplat 的 2.9 GB 权重不够，
> 还必须准备 **VGGT-1B 的约 5 GB 权重**。本机已把两处路径改成 local directory，避免再从 HuggingFace 下载。

### 2.6 Step 5：高斯元是什么

一个 3D 高斯元用一组参数表示一个"椭球形的、带透明度的颜色团"：

```text
G_i(x) = exp( -1/2 (x - μ_i)^T Σ_i^{-1} (x - μ_i) )
Σ_i = R_i diag(s_i^2) R_i^T
```

| 参数 | 含义 | 维度 |
| --- | --- | --- |
| μ（mean） | 椭球中心（世界坐标） | 3 |
| s（scale） | 三个轴上的尺度 | 3 |
| R（rotation） | 四元数表示的旋转 | 4 |
| opacity | 不透明度 | 1 |
| SH coefficients | 球谐颜色（视角相关） | 模型配置 `sh_degree=4` |

渲染时，把每个 3D 高斯投影到屏幕上的 2D 椭圆，按深度排序后用 alpha 混合完成；这就是 Gaussian Splatting。可参考 Kerbl et al. 的原始 3DGS 论文（见参考文献）。

### 2.7 PLY 导出与属性

本次导出调用官方 `export_ply()`，生成的二进制 PLY 头如下：

```text
ply
format binary_little_endian 1.0
element vertex 4062946
property float x
property float y
property float z
property float nx
property float ny
property float nz
property float f_dc_0
property float f_dc_1
property float f_dc_2
property float opacity
property float scale_0
property float scale_1
property float scale_2
property float rot_0
property float rot_1
property float rot_2
property float rot_3
end_header
```

要点：

- **每个高斯 17 个 float（68 字节）**：`4,062,946 × 68 = 276,280,328` 字节，加文件头正好是 **276,280,745 字节**。
- `f_dc_0..2` 是球谐的 DC（基色）项；**这里没有 `f_rest_*` 高阶球谐项**。原因是 `export_ply(..., save_sh_dc_only=True)` 的默认行为：
  ```python
  # Since current model use SH_degree = 4,
  # which require large memory to store, we can only save the DC band to save memory.
  f_dc = harmonics[..., 0]
  f_rest = harmonics[..., 1:].flatten(start_dim=1)
  dtype_full = [(attribute, "f4") for attribute in
                construct_list_of_attributes(0 if save_sh_dc_only else f_rest.shape[1])]
  ```
- 因此当前 PLY 是**视角无关的基色版本**，体积较小，适合查看/交换；如果需要完整的视角相关颜色，应导出 `.pt` 或把 `save_sh_dc_only` 设为 `False`（体积会显著变大）。
- `scale_0..2` 写入时是 `log(scale)`；`opacity` 直接写入模型输出的不透明度（本次运行数值在 [0,1] 内）。
- `nx/ny/nz` 本次导出为全 0（占位），不影响高斯渲染。

### 2.8 渲染

渲染使用 `gsplat` 的 CUDA 光栅化实现：

- 官方 `inference.py` 调用 `save_interpolated_video()`：
  - 用模型估计的 31 个位姿做相机轨迹插值；
  - 逐帧用 gsplat 渲染 RGB 和深度；
  - 输出 `rgb.mp4` 和 `depth.mp4`。
- 本次输出：

```text
frames/classroom/rgb.mp4     33.00 s, 448x448, 10 fps
frames/classroom/depth.mp4   33.00 s, 448x448, 10 fps
```

- 这些视频是**沿估计相机轨迹的漫游视频**，不是交互式的 3D 查看；交互式查看需要专门的 3DGS viewer。

### 2.9 如何查看结果

1. **直接看渲染视频**（最快）：
   - 运行后输出：`outputs/classroom_rgb.mp4`、`outputs/classroom_depth.mp4`；
   - 仓库里也放了演示视频：`samples/classroom_rgb.mp4`、`samples/classroom_depth.mp4`；
   - 可以直接在 `samples/` 里查看，或从你的服务器下载到本地。
2. **在电脑上交互查看 PLY**：
   - 下载 `outputs/classroom_gaussians.ply`；
   - 用支持 3DGS PLY 的查看器打开，例如 SuperSplat（<https://superspl.at/editor>）、antimatter15/splat（<https://antimatter15.com/splat/>）或原版 3DGS 的 SIBR viewer；
   - 当前 PLY 有 406 万个高斯、约 264 MB，浏览器里可能较卡顿，可先做剪枝/降采样。
3. **交互式 3DGS 查看页**
   - [启动 FastAPI 和网页](web/README.md) 后，首页可拍摄或选片。确认上传后显示已发送字节和百分比，服务器确认后进入任务页。抽帧、重建、打包分别显示，轻量版一发布即可打开。
   - 若本机有 `outputs/mobile-viewer-preview/` 中的两份教室 SOG，可在首页直接打开教室示例。示例独立于新任务的重建结果。
   - 默认加载轻量版（25 万个高斯，3.09 MB）。点底部的高清版（100 万个高斯，11.82 MB）可在同一视角对比。两档均加载后，在当前页面断网仍可切换、旋转、缩放和复位。
   - 首页或进度页打开“任务仓库”，可查看本机保存的任务记录，按状态筛选并继续查看。旧任务需原浏览器会话仍有效才能从服务器补回。进度页的“连接记录”可与 `data/jobs/access.log` 里的请求编号对应。
   - 新任务完成后，任务页或仓库会把各档模型保存到本机浏览器。HTTPS 生产版完成页面缓存和模型保存后可离线重开。服务器长期保留已入队的原视频，任务失败或过期后仍可在任务目录找到 `input.mp4`。服务器模型在收到保存确认后释放，未确认的保留 24 小时。
   - 默认自由漫游。单指转向、双指平移、捏合进退，可以穿过原焦点。点右侧“自由”可切换至环绕模式，回转箭头恢复初始视角。真机流畅度与内存占用待测，详见[手机端架构](docs/MOBILE_ARCHITECTURE.zh-CN.md)。

---

## 3. 环境配置

### 3.1 机器与系统

| 项目 | 值 |
| --- | --- |
| 平台 | AutoDL 容器 |
| 系统 | Ubuntu 22.04 |
| GPU | NVIDIA GeForce RTX 4080 SUPER，32 GB（`nvidia-smi` 显示 32760 MiB） |
| 显存用途 | 本次推理峰值 13.25 GiB |
| 内存 | 约 503 GiB |
| 驱动 | 595.71.05，驱动端 CUDA 13.2 |
| CUDA Toolkit | `/usr/local/cuda-12.1`，nvcc 12.1.105 |
| 数据盘 | `/root/autodl-tmp`，50 GB |
| 系统盘 | 30 GB，剩余约 4.9 GB（**不要往系统盘装环境**） |
| 工作区 | `$WORKDIR` |

> 注意：`/usr/local/cuda-12.1` 不在默认 PATH 里；编译 curope 时需要
> `export CUDA_HOME=/usr/local/cuda-12.1` 和 `export PATH=$CUDA_HOME/bin:$PATH`。
> 系统默认 `python` 命令不存在；base 是 Python 3.12，需使用本项目专用环境。

### 3.2 软件版本

| 包 | 版本 |
| --- | --- |
| Python | 3.10.22（conda 环境 `envs/anysplat`） |
| torch | 2.2.0+cu121 |
| torchvision | 0.17.0+cu121 |
| torchaudio | 2.2.0+cu121 |
| numpy | 1.25.0 |
| xformers | 0.0.24 |
| torch_scatter | 2.1.2+pt22cu121 |
| gsplat | 1.4.0+pt22cu121 |
| lightning | 2.6.6 |
| imageio-ffmpeg | 0.8.2 |
| 其他 | einops、hydra-core、omegaconf、timm、e3nn、lpips、plyfile、scikit-video、opencv-python、Pillow、huggingface_hub、safetensors 等 |

完整版本见服务器日志与 `pip list`；关键 pinned 版本是 torch 2.2.0+cu121 与 gsplat 的 `pt22cu121` 轮子。

### 3.3 代码与模型权重

| 内容 | 来源 | 本地路径/大小 |
| --- | --- | --- |
| AnySplat 代码 | <https://github.com/InternRobotics/AnySplat>（commit `5f5e208`） | `AnySplat/` |
| AnySplat 权重 | <https://huggingface.co/lhjiang/anysplat> | `models/anysplat/`，`model.safetensors` = 2,944,896,024 字节 |
| VGGT-1B 权重 | <https://huggingface.co/facebook/VGGT-1B> | `models/vggt-1b/`，`model.safetensors` = 5,026,367,224 字节 |
| VGGT-1B 配置 | 同上 | `models/vggt-1b/config.json` |

> **网络说明**：该实例直接访问 `github.com` 和 `huggingface.co` 不通（HTTP 000）。
> 本机使用的是：
> - GitHub 镜像：`https://gh-proxy.com/https://github.com/...`
> - HuggingFace 镜像：`https://hf-mirror.com/...`（或 `HF_ENDPOINT=https://hf-mirror.com`）
> - PyTorch 官方 wheel 很慢时，用 SJTU 镜像 `https://mirror.sjtu.edu.cn/pytorch-wheels/cu121/`。
>
> 如实际更换实例/网络，请先验证这些镜像是否可用。

### 3.4 复现命令（按顺序）

> 推荐直接运行 `bash scripts/setup_env.sh`：它封装了 (1)–(6) 的步骤，并会自动下载需要的 wheel。下面命令是手工复现步骤，路径以 `$WORKDIR` 为准。

#### (1) 创建 Python 3.10 环境

```bash
cd "$WORKDIR"
source "$(conda info --base)/etc/profile.d/conda.sh"
conda create -p $WORKDIR/envs/anysplat python=3.10 -y
conda activate $WORKDIR/envs/anysplat
```

#### (2) 安装 PyTorch 2.2.0 + cu121

```bash
export CUDA_HOME=/usr/local/cuda-12.1
export PATH=$CUDA_HOME/bin:$PATH
export PIP_CACHE_DIR=$WORKDIR/.cache/pip
export TMPDIR=$WORKDIR/.tmp

# 官方源（本机速度慢）；也可以换用 SJTU 镜像后安装本地 wheel
pip install --no-cache-dir torch==2.2.0 torchvision==0.17.0 torchaudio==2.2.0 \
  --index-url https://download.pytorch.org/whl/cu121
```

本机实际做法：用 SJTU 镜像下载以下三个 wheel 到 `wheels/`，再 `pip install` 本地文件，避免官方源约 180 KB/s 的慢速：

```text
torch-2.2.0+cu121-cp310-cp310-linux_x86_64.whl
torchvision-0.17.0+cu121-cp310-cp310-linux_x86_64.whl
torchaudio-2.2.0+cu121-cp310-cp310-linux_x86_64.whl
```

#### (3) 拉代码（GitHub 走镜像）

```bash
cd "$WORKDIR"
# 推荐：克隆、固定 commit 并应用本地路径补丁
bash scripts/clone_anysplat.sh
# 手工等价操作：
# git clone https://gh-proxy.com/https://github.com/InternRobotics/AnySplat.git
# git -C AnySplat checkout 5f5e208a7dd57d52e43ea0d553a95eab526e8775
```

#### (4) 安装依赖

本仓库的 `requirements.txt` 只列出推理路径需要的包；上游 AnySplat 的 `requirements.txt` 里的
`pytorch3d` 是 `git+https://github.com/...`，在无法直连 GitHub 的机器上会失败，故不使用它。

```bash
pip install --no-cache-dir -r requirements.txt
pip install --no-cache-dir xformers==0.0.24 \
  "wheels/torch_scatter-2.1.2+pt22cu121-cp310-cp310-linux_x86_64.whl" \
  "wheels/gsplat-1.4.0+pt22cu121-cp310-cp310-linux_x86_64.whl"
# 加载 AnySplat 时还会 import lightning，需要补装
pip install --no-cache-dir lightning
# 官方 inference.py 写 mp4 需要 ffmpeg 插件
pip install --no-cache-dir imageio-ffmpeg
```

`requirements.txt` 的核心内容：

```text
numpy==1.25.0
tqdm
omegaconf
hydra-core
jaxtyping
beartype
einops
colorama
scikit-image
colorspacious
matplotlib
imageio
timm
dacite
lpips
e3nn
plyfile
tabulate
svg.py
scikit-video
opencv-python
Pillow
huggingface_hub
pydantic
safetensors
scipy
lightning
imageio-ffmpeg
```

> **不需要 `pytorch3d`**：仓库里只有训练损失 / post-opt 用到它，推理路径不 import。
> 上游 `requirements.txt` 里的 `pytorch3d` 是 `git+GitHub`，在无法直连 GitHub 的机器上会失败，故跳过。

#### (5) 编译 curope

AnySplat 的 CroCo 相关代码会 import `curope` 扩展：

```bash
cd $WORKDIR/AnySplat/src/model/encoder/backbone/croco/curope
export CUDA_HOME=/usr/local/cuda-12.1
export PATH=$CUDA_HOME/bin:$PATH
python setup.py build_ext --inplace
```

本次编译约 3.5 分钟，生成的
`curope.cpython-310-x86_64-linux-gnu.so` 约 304 KB。
若编译慢或失败，可设置 `TORCH_CUDA_ARCH_LIST=8.9`（RTX 4080 SUPER 是 sm_89）后重试。

#### (6) 下载权重

```bash
export HF_ENDPOINT=https://hf-mirror.com
export HF_HOME=$WORKDIR/.cache/huggingface
# AnySplat 权重（约 2.9 GB）
huggingface-cli download lhjiang/anysplat --local-dir $WORKDIR/models/anysplat
# VGGT-1B 权重（约 5 GB；AnySplat 初始化必须用）
huggingface-cli download facebook/VGGT-1B --local-dir $WORKDIR/models/vggt-1b
```

本机实际下载时，VGGT-1B 单连接很慢，最终采用多段 `curl -r` 并行下载后拼接；最终文件大小校验为 **5,026,367,224 字节**。AnySplat 权重为 **2,944,896,024 字节**。

#### (7) 让 AnySplat 读取本地权重

推荐直接运行 `bash scripts/clone_anysplat.sh`，它会在克隆后自动应用
`patches/anysplat_local_paths.patch`。补丁只改两处，使代码从环境变量读取本地路径：

`AnySplat/src/model/encoder/anysplat.py`：

```python
# 让 VGGT-1B 从本地目录加载
model_full = VGGT.from_pretrained(os.environ.get("VGGT_MODEL_DIR", "facebook/VGGT-1B"))
```

`AnySplat/inference.py`：

```python
# 让 AnySplat 权重与输入帧目录从环境变量读取
model = AnySplat.from_pretrained(os.environ.get("ANYSPLAT_MODEL_DIR", "lhjiang/anysplat"))
image_folder = os.environ.get("FRAMES_DIR", "examples/vrnerf/riverview")
```

> 如果不改，运行时会在 `VGGT.from_pretrained("facebook/VGGT-1B")` 这一步尝试访问
> `huggingface.co`，而该地址在这台机器上不通。

#### (8) 抽帧与推理

```bash
cd "$WORKDIR"

# 抽帧（需要 ffmpeg；脚本会自动使用 env 中的 imageio-ffmpeg）
bash scripts/extract_frames.sh "/path/to/空教室.mp4" "frames/classroom" 2

export CUDA_HOME=/usr/local/cuda-12.1
export PATH=$CUDA_HOME/bin:$PATH
export TMPDIR="$WORKDIR/.tmp"
export HF_HUB_OFFLINE=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True

# 自定义脚本：只做推理 + 导出 PLY + 保存位姿
envs/anysplat/bin/python scripts/run_infer.py
# 可选：等间隔抽样，降低显存（16 帧约 8.16 GiB）
envs/anysplat/bin/python scripts/run_infer.py --frames 16

# 官方脚本：额外渲染 rgb.mp4 / depth.mp4
bash scripts/run_official_inference.sh
```

### 3.5 目录结构

仓库初始内容：

```text
project6-anysplat/
├── README.md
├── LICENSE
├── THIRD_PARTY_NOTICES.md
├── requirements.txt
├── .gitignore
├── configs/paths.example.env
├── web/                         # Vue 3 + SuperSplat Viewer
├── server/                      # FastAPI + SQLite + single GPU worker
├── scripts/
│   ├── clone_anysplat.sh
│   ├── setup_env.sh
│   ├── download_weights.sh
│   ├── extract_frames.sh
│   ├── run_infer.py
│   ├── run_official_inference.sh
│   └── mem_test.py
├── patches/anysplat_local_paths.patch
├── samples/
│   ├── preview.jpg
│   ├── classroom_rgb.mp4
│   └── classroom_depth.mp4
└── results/metrics.json
```

运行脚本后会生成（已被 `.gitignore` 忽略，不随仓库分发）：

```text
$WORKDIR/
├── AnySplat/                  # clone 的代码（commit 5f5e208 + patch）
├── envs/anysplat/             # Python 3.10 环境
├── models/
│   ├── anysplat/              # config.json + model.safetensors (2.94 GB)
│   └── vggt-1b/               # config.json + model.safetensors (5.03 GB)
├── frames/classroom/          # 31 张 448 输入帧
├── outputs/                   # PLY、poses、渲染视频
├── wheels/                    # 下载的 wheel
└── .cache/ .tmp/              # 缓存
```

本仓库**不包含**原始视频、模型权重、264 MB PLY 和 Python 环境；它们由脚本生成或另行提供。

### 3.6 已知问题与踩坑

| 问题 | 现象 | 解决 |
| --- | --- | --- |
| 系统没有 `python` | `command not found` | 用 `envs/anysplat/bin/python`，或先 `conda activate` |
| 系统盘空间小 | 测试机系统盘只剩 4.9 GB | 环境、缓存、权重全部放数据盘/工作目录（`$WORKDIR`） |
| conda 插件报错 | `conda-content-trust ... cryptography` | 可忽略；会打印但 env 可用。不要用 `CONDA_NO_PLUGINS=true`，否则 libmamba solver 会被禁用 |
| GitHub 直连失败 | `curl` 返回 000 | 用 `gh-proxy.com` 镜像；或从本地上传 |
| HuggingFace 直连失败 | 同上 | `HF_ENDPOINT=https://hf-mirror.com` |
| PyTorch 官方源慢 | 约 180 KB/s | 用 SJTU 镜像并安装本地 wheel |
| 缺少 VGGT-1B | 只下 AnySplat 会在初始化时失败 | 额外下载约 5 GB 的 VGGT-1B |
| curope 缺失 | import `curope` 失败 | 在 `curope/` 下 `python setup.py build_ext --inplace` |
| 缺 `lightning` | import `src.dataset...` 失败 | `pip install lightning` |
| 官方 inference 写 mp4 失败 | `TiffWriter.write() got unexpected keyword argument 'fps'` | `pip install imageio-ffmpeg` 后重跑 |
| PLY 很大 | 原始文件约 264 MB，手机加载压力大 | 用 SplatTransform 生成分档 SOG |

### 3.7 许可证（重要）

- **AnySplat**：HuggingFace 模型卡标注为 **MIT**（<https://huggingface.co/lhjiang/anysplat>）。
- **VGGT-1B**：HuggingFace 模型卡标注为 **CC-BY-NC-4.0**（<https://huggingface.co/facebook/VGGT-1B>），仅限非商业用途。
- **原版 3DGS**：代码/论文为研究用途、非商业许可；本项目用于课程研究。
- 提交/展示时请在 PPT 的“参考文献/致谢”中注明使用了 AnySplat、VGGT 和 gsplat，并遵守各自许可。

---

## 4. 结果与评估

### 4.1 本次实测结果

| 指标 | 数值 |
| --- | --- |
| 输入帧数 | 31 |
| 输入尺寸 | 448×448 |
| 模型加载 | 40.6 s |
| 推理 | 3.68 s |
| 高斯数（体素化后） | 4,062,946 |
| 显存峰值 | 13.25 GiB |
| PLY 大小 | 276,280,745 字节 |
| 渲染视频 | 33 s，448×448，10 fps |

### 4.2 定性观察

- 教室的**桌椅、黑板、讲台**能恢复出来，整体结构可辨认；
- 窗户区域有重影/模糊，主要是因为视频有反光、透光，且拍摄只有一遍；
- 视频是竖屏，AnySplat 取中心 448×448，**上下各裁掉约 22%**；
- 宿舍二楼视频主要是白墙/天花板，纹理极少，不适合作为主测试数据。

### 4.3 推理显存实测（能降多少）

固定 448×448、同一模型，仅改变输入帧数。模型加载后 CUDA 已分配约 **2.74 GiB**，主要峰值来自多视图注意力/激活：

| 输入帧数 | 推理时间 | 峰值显存 | 体素化后高斯 |
| --- | --- | --- | --- |
| 8 | 1.23 s | **6.65 GiB** | 1,199,721 |
| 16 | 1.53 s | **8.16 GiB** | 1,956,044 |
| 24 | 2.34 s | **10.88 GiB** | 3,049,704 |
| 31 | 3.22 s | **13.25 GiB** | 4,062,946 |

结论与建议：

- **减少视图数是最有效的手段**：31→16 帧，峰值从 13.25 GiB 降到 8.16 GiB（约 -38%），推理时间从 3.22 s 降到 1.53 s。
- 8 帧约 6.65 GiB，可压进较小的显卡，但覆盖会明显不足；16 帧适合显存受限的预览，24/31 帧质量更稳。
- 减少帧数时要**等间隔抽样**，不要只取前 16 张；例如从 31 张里 `np.linspace(0, 30, 16)` 取索引。
- 还可以尝试 `torch.autocast("cuda", dtype=torch.bfloat16)`（尚未实测）；模型内部 aggregator 已经是 bf16。降低输入分辨率或分块推理需要改 448 预处理/位姿对齐，工程量和质量风险更大，不作为首选。

### 4.4 分批推理（设计，尚未实现）

如果不想减少总帧数，可以采用「重叠分块 + 共享帧对齐」：

1. 31 帧切成 3 块，每块 12–16 帧，相邻块重叠 4–6 帧（约 30%）。
2. 模型只加载一次，串行推理各块；每块输出高斯 + 位姿，块间清空显存。16 帧峰值约 8.16 GiB。
3. 用重叠帧的相机中心/朝向求 **Sim(3)**（Umeyama）对齐各块；单目块尺度不一致，不能只用 SE(3)。
4. 变换高斯：`μ' = sRμ + t`、`scale' = s·scale`、`rot' = R·rot`；拼接、去重/剪枝，可选短优化。
5. 导出 PLY，转换为 SOG 后渲染。

代价：块间缺少全局注意力，可能出现接缝/重影；对齐依赖重叠帧，重叠不足或位姿不准会错位。需要先确认 `extrinsic` 的方向；对齐失败时可用 COLMAP/VGGT 的全局位姿做兜底。该方案未在本项目中实现，属于下一步可验证的方向。

### 4.5 下一步（尚未完成）

1. **服务端部署**。配置 HTTPS、任务保留期限和磁盘限额，补充中断后的分档续做。
2. **采集与进度**。在 Android 真机上验证相机录制、取消、弱网上传和后台恢复。
3. **手机查看器**。在 Android 真机上验证切档、离线操作和内存占用。
4. **指标**：模型体积、加载时间、手机 FPS、峰值内存；与原始渲染的 PSNR/SSIM/LPIPS；
5. **采集改进**：教室拍两圈（高/低各一圈），覆盖更完整；关窗帘、锁曝光。

---

## 5. 参考文献

### 5.1 核心方法

1. **AnySplat** — Lihan Jiang, Yucheng Mao, Linning Xu, Tao Lu, Kerui Ren, Yichen Jin, Xudong Xu, Mulin Yu, Jiangmiao Pang, Feng Zhao, Dahua Lin, Bo Dai. *AnySplat: Feed-forward 3D Gaussian Splatting from Unconstrained Views.* ACM Transactions on Graphics (TOG), 44(6), 2025；SIGGRAPH Asia 2025。
   - arXiv: <https://arxiv.org/abs/2505.23716>
   - 项目页: <https://city-super.github.io/anysplat/>
   - 代码: <https://github.com/InternRobotics/AnySplat>
   - 权重: <https://huggingface.co/lhjiang/anysplat>
2. **VGGT** — Jianyuan Wang, Minghao Chen, Nikita Karaev, Andrea Vedaldi, Christian Rupprecht, David Novotny. *VGGT: Visual Geometry Grounded Transformer.* CVPR 2025（Best Paper）。
   - arXiv: <https://arxiv.org/abs/2503.11651>
   - 代码: <https://github.com/facebookresearch/vggt>
   - 权重: <https://huggingface.co/facebook/VGGT-1B>
3. **3D Gaussian Splatting** — Bernhard Kerbl, Georgios Kopanas, Thomas Leimkühler, George Drettakis. *3D Gaussian Splatting for Real-Time Radiance Field Rendering.* ACM Transactions on Graphics, 42(4), 2023。
   - arXiv: <https://arxiv.org/abs/2308.04079>
   - 代码: <https://github.com/graphdeco-inria/gaussian-splatting>
4. **gsplat** — Nerfstudio 的 3DGS 开源库：<https://github.com/nerfstudio-project/gsplat>
   - 论文: *gsplat: An Open-Source Library for Gaussian Splatting*（2024）
5. **CroCo** — Philippe Weinzaepfel et al. *CroCo: Self-Supervised Pre-training for 3D Vision Tasks by Cross-View Completion.* NeurIPS 2022。arXiv: <https://arxiv.org/abs/2210.10716>
   - 本仓库的 CroCo/curope 代码来自该工作。

### 5.2 训练数据（AnySplat 使用，本项目的预训练权重来自这些数据）

- **CO3Dv2** — Reizenstein et al. *Common Objects in 3D: Large-Scale Learning and Evaluation of Real-life 3D Category Reconstruction.* ICCV 2021。arXiv: <https://arxiv.org/abs/2109.00512>
- **DL3DV-10K** — Ling et al. *DL3DV-10K: A Large-Scale Scene Dataset for Deep Learning-based 3D Vision.* CVPR 2024。arXiv: <https://arxiv.org/abs/2312.16256>
- **ScanNet++** — Yeshwanth et al. *ScanNet++: A High-Fidelity Dataset of 3D Indoor Scenes.* ICCV 2023。arXiv: <https://arxiv.org/abs/2308.11417>

### 5.3 压缩与移动端方向

- **3DGS 压缩综述** — Bagdasarian et al. *3dgs.zip: A survey on 3D Gaussian Splatting compression methods.* arXiv: <https://arxiv.org/abs/2407.09510>
- [SuperSplat Viewer](https://developer.playcanvas.com/user-manual/supersplat/developers/viewer-api/) 与 [SplatTransform](https://developer.playcanvas.com/user-manual/splat-transform/)。

### 5.4 课程与选题

- 课程主页: <https://cslinzhang.github.io/home/CV/CV.htm>
- 选题 6 页面: <https://cslinzhang.github.io/home/CV/Projects/Mobile3DGS.htm>
- 3DGS 项目页（选题参考）: <https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/>

---

## 6. 复现检查清单

- [ ] `$WORKDIR/envs/anysplat` 存在，`python --version` 为 3.10.x
- [ ] `torch.cuda.is_available()` 为 True，torch 为 2.2.0+cu121
- [ ] `models/anysplat/model.safetensors` 大小为 2,944,896,024
- [ ] `models/vggt-1b/model.safetensors` 大小为 5,026,367,224
- [ ] `AnySplat/src/model/encoder/anysplat.py` 中的 VGGT 路径已指向本地
- [ ] `curope` 的 `.so` 已生成
- [ ] `frames/classroom` 有 31 张图
- [ ] `scripts/run_infer.py` 能运行，输出 `outputs/classroom_gaussians.ply`
- [ ] 官方 `inference.py` 能输出 `classroom_rgb.mp4` / `classroom_depth.mp4`
- [ ] `imageio-ffmpeg` 已安装（否则写 mp4 会失败）

---

*本文件是 project6-anysplat 的中文技术文档；内容以测试环境为准，若更换机器请相应调整 GPU、CUDA 和路径。*
"# CV_project" 
