# Mobile 3DGS 项目架构

[手机端架构](MOBILE_ARCHITECTURE.zh-CN.md) · [English version](ARCHITECTURE.md) · [现有重建流程](../README.md) · [实验记录](../results/metrics.json)

> **当前进度** ｜ [手机 Web 应用](../web/README.md)和[本地任务服务](../server/README.md)已联调。桌面 Chrome 实传教室视频，完成抽帧、AnySplat 推理、分档压缩与交互查看。原生相机唤起、弱网和性能待真机验收。

**一次拍摄，一次上传，下载后在手机上自由查看。** 手机浏览器负责采集、上传、下载和渲染。服务器从视频估计相机位姿并生成 3D 高斯模型。场景打开后，用户改变视角时由手机 GPU 重绘，无需向服务器逐帧请求画面。

[选题 6](https://cslinzhang.github.io/home/CV/Projects/Mobile3DGS.htm)要求手机采集和手机查看，允许服务器计算，没有实时帧率门槛。本项目用一个可直接演示的标准验收本地渲染。**模型加载完成后切断网络，保持当前页面打开，仍可转动视角、平移、缩放并复位。** 离线重新打开页面、原生 App 和多服务器调度留作后续扩展。

## 1. 系统边界

```mermaid
flowchart TB
    subgraph Phone["Phone • Mobile browser"]
        Capture["Camera or gallery"]
        UI["Upload and job status"]
        View["Vue 3 + SuperSplat Viewer • WebGL2"]
        Capture --> UI
    end
    subgraph Host["GPU server • One host"]
        API["FastAPI • HTTPS gateway"]
        Jobs[("SQLite • Jobs and ownership")]
        Raw[("Private files • Video, frames, PLY, poses")]
        Worker["One GPU worker • FFmpeg + AnySplat / VGGT"]
        Pack["SplatTransform · Encode and validate"]
        Files[("Published files • Manifest and SOG profiles")]
        API -->|Enqueue| Jobs
        API -->|Store video| Raw
        Jobs <-->|Claim and update| Worker
        Raw <-->|Read and write| Worker
        Raw -->|PLY and poses| Pack
        Worker -->|Run packer| Pack
        Pack -->|Publish| Files
        Files -->|Read after access check| API
    end
    UI -->|Video and status requests| API
    API -->|Manifest and one model| View
```

| 模块 | 首版技术选型 | 职责 |
| --- | --- | --- |
| 手机 Web 应用 | Vue 3、TypeScript、Vite、SuperSplat Viewer | 拍摄或选片、上传和查询进度、下载一个模型档位、处理触摸操作 |
| HTTP 服务 | FastAPI、Uvicorn | 管理会话、校验视频、创建任务、查询状态、授权下载 |
| 任务与文件 | SQLite、本机数据盘 | SQLite 保存任务状态、归属和结果索引，视频和模型保存在独立目录 |
| 重建进程 | 单 GPU、FFmpeg、AnySplat、VGGT-1B | 并行抽帧，按入队顺序在常驻进程中联合估计位姿并生成高斯 |
| 模型打包 | Python、plyfile、Node.js、SplatTransform | 规范化 PLY，生成初始镜头，分档精简并发布 SOG |
| 离线评估 | gsplat、真机浏览器 | 固定视角对比、采集加载和交互性能，支持答辩复现 |

公网入口通过 frp 透传 TCP 443。GPU 主机上的 Caddy 终止 HTTPS、自动管理证书，再通过回环地址连接 FastAPI。静态网页和 `/api/v1/` 接口同源。独立进程持有模型。推理、预剪枝和 WebGPU 合并互斥，CPU 抽帧、导出和编码可以与其他任务的 GPU 工作重叠。手机在排队期间仍能查询状态。

## 2. 一次任务如何完成

```mermaid
sequenceDiagram
    participant P as Phone
    participant A as API
    participant Q as SQLite
    participant W as GPU worker
    participant D as Disk
    P->>A: POST /api/v1/jobs (video)
    A->>D: Validate and save input
    A->>Q: Insert queued job
    A-->>P: 202 Accepted + job_id
    W->>Q: Claim one queued job
    W->>D: Extract frames, reconstruct and pack lite
    alt Lite published
        W->>Q: packing + manifest revision 1
        P->>A: Poll job, fetch manifest and lite.sog
        A-->>P: Initial camera and light scene
        par Local interaction
            P->>P: Render and handle gestures
        and Background packaging
            W->>D: Build and verify quality.sog
            W->>Q: ready + revision 2 or lite with warning
            P->>A: Poll until ready and refresh changed manifest
        end
        opt Quality available and selected
            P->>A: GET quality.sog
            A-->>P: Detailed scene
            P->>P: Restore current viewpoint
        end
    else No usable profile
        W->>Q: failed
        P->>A: Read failure and recovery action
    end
```

### 手机端页面

1. **采集页**。提供后置摄像头拍摄和相册选择两个入口。提示缓慢移动、保持画面重叠并将主体放在中央。预览视频后手动确认上传。首版先支持已验证过的 MP4/H.264 输入，其他编码给出明确提示。
2. **处理页**。上传时按字节显示百分比，服务端运行时显示实际阶段和耗时。浏览器保存 `job_id`，刷新或回到前台后恢复查询。网络中断只重试未完成的请求。
3. **查看页**。默认加载轻量版，从实拍相机视角开始。自由模式下单指转向、双指平移、捏合进退。支持环绕观察和复位。切换画质时保留模式和当前相机，释放上一份模型的 GPU 资源。
4. **任务仓库**。按任务 ID 将记录保存到浏览器本地，回到仓库时同步当前会话的历史任务。可筛选状态、继续查询或直接打开模型。

使用 [SuperSplat Viewer](https://developer.playcanvas.com/user-manual/supersplat/developers/viewer-api/) 的 `createViewer` 挂载到 Vue 组件。首版用 WebGL2 做本地渲染。轻量版可用时即可查看，高清版随后按需下载。相机入口、进度、组件生命周期和切档回退见[手机端架构](MOBILE_ARCHITECTURE.zh-CN.md)。

## 3. 服务器重建流程

[教室实验](../results/metrics.json)使用 15.61 秒视频，按 2 FPS 取 31 帧，输入分辨率为 448 × 448。记录的模型加载耗时为 40.6 秒，前向推理为 3.68 秒，峰值显存为 13.25 GiB。产出 4,062,946 个高斯，原始 PLY 为 276,280,745 字节。这些是已有单次实验的数据，手机端延迟和流畅度需要另测。

| 阶段 | 复用与改造 |
| --- | --- |
| 环境准备 | 在部署时依次运行 [clone_anysplat.sh](../scripts/clone_anysplat.sh)、[setup_env.sh](../scripts/setup_env.sh)、[download_weights.sh](../scripts/download_weights.sh)。检查补丁、两套权重和 CUDA，服务启动后不再逐任务下载 |
| 抽帧 | [服务端](../server/pipeline.py)按 6 fps 提取中心裁切灰度图。[选帧算法](../scripts/frame_selection.py)按运动量确定帧数，预算允许时以最低密度为约束做动态规划。只导出选中的原分辨率 JPEG，并记录选帧日志 |
| 推理 | [常驻进程](../server/inference.py)按时间顺序读取全部选中图像，最多 80 帧，一次推理得到位姿和高斯 |
| 打包 | 读取同一任务的 PLY 和相机参数，用 SplatTransform 分档发布模型。失败时复用原始结果 |
| 调试与评估 | [官方渲染脚本](../scripts/run_official_inference.sh)会重新推理，只用于离线对照。对外服务无需再生成 RGB 和深度视频 |

**原 2 fps 对照组。** 以下 Linux 命令用于在独立目录复现 K0。自适应选帧的上传流程见[服务启动说明](../server/README.md#adaptive-keyframe-selection)。

```bash
bash scripts/extract_frames.sh "$JOB/input/video.mp4" "$JOB/frames" 2
FRAMES_DIR="$JOB/frames" envs/anysplat/bin/python scripts/run_infer.py \
  --frames 31 --out "$JOB/raw/scene.ply"
```

离线脚本通过 `--out` 修改 PLY 路径，位姿文件写到同目录下的 `classroom_poses.pt`。在线服务按任务隔离输入输出目录。公网和预览入口启动时后台加载模型，API 单独运行时在首次推理时加载。后续任务复用权重。[CPU 导出器](../server/prepare.py)直接写标准化 PLY，保留原来的四元数转换、不透明度和相机计算。

## 4. 手机模型与相机约定

### 4.1 从 PLY 到 SOG

AnySplat 只推理一次。服务器先用完整模型确定查看器初始相机。当高斯数超过高清预算时，使用推理时的有序输入图像和预测相机，对标准化 PLY 执行[自适应高斯剪枝](../scripts/adaptive_pruning.py)。剪枝失败则使用原始标准化 PLY。

[压缩模块](../scripts/gaussian_packing.py)用 [SplatTransform](https://developer.playcanvas.com/user-manual/splat-transform/) 生成 SOG v3。根据校验后的实际输入数量复用完整的合并轮次，在下一轮减半将低于高清预算前停止。两档使用同一份未量化的中间 PLY。无可共享轮次时直接使用本次合并的输入。轻量版先发布，使用中间文件的分支失败时回到原始标准化 PLY 重试。手机一次只加载一档。

| 档位 | 目标高斯数 | 本地样本字节数 | 用途 |
| --- | ---: | ---: | --- |
| `lite` | 250,000 | 3,091,391 | 默认打开，资源不足时回退 |
| `quality` | 1,000,000 | 11,816,262 | 主动选择高清，对比同一视角的细节 |
| 完整模型 | 4,071,524 | 37,380,471 | SOG 编码对照，仅离线评估 |

上表来自本地 `outputs/local-31/` 的一次独立实验，原始 PLY 为 276,864,049 字节，和第 3 节的历史运行分开记录。SOG 大小随场景变化，清单读取实际字节数。若原始高斯数不足预算，保留有效数量，两档相同时只发布一份。

1. 按属性名读取[当前导出器](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/ply_export.py)的结果，核对有限值、尺度和四元数。对这版 AnySplat 导出，沿用本地验证路径，将线性不透明度转为标准 PLY 的 logit 并还原导出时的四元数重排，匹配 gsplat 的旋转约定。禁止对已标准化的 PLY 重复转换。
2. 在任务私有目录运行下列[两步转换](https://developer.playcanvas.com/user-manual/splat-transform/cli-reference/)。用 `--decimate-adaptive` 按局部误差合并高斯，再编码 SOG。减量后的 `opacity_linear` 由工具处理。
3. 对每档检查可解码性、实际数量和字节数。先发布不可变模型文件，再原子替换清单，最后更新 SQLite 中的版本和状态。版本 1 只列轻量版，版本 2 追加高清版。未验证的文件不可下载。

```bash
# 以教室预剪枝到 400 万个高斯为例
splat-transform pruned.ply --decimate-adaptive 1000000 common.ply
splat-transform common.ply --decimate-adaptive 250000 lite.ply
splat-transform --gpu cpu --sog-version 3 lite.ply lite.sog
# 校验并发布轻量版，直接编码已有的 100 万个高斯生成高清版
splat-transform --gpu cpu --sog-version 3 common.ply quality.sog
```

### 4.2 相机坐标与初始视角

[位姿预测代码](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/anysplat.py)输出相机到世界矩阵 `C` 和归一化内参，[上游渲染器](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/decoder/decoder_splatting_cuda.py)在渲染时才取逆。

- 选择拍摄轨迹中视野覆盖良好的有效帧，取位置 `p = C[:3,3]`、前向 `f = C[:3,2]` 和中央可见高斯的中位正深度 `d`。
- 对本地测试使用的 SOG 和 SuperSplat Viewer 1.44.0，服务端使用 `T(x,y,z) = (-x,-y,z)` 匹配查看器加载时的轴变换。初始镜头为 `position = T(p)`、`target = T(p + d × f)`。由方形输入的归一化焦距得到 `fov = degrees(2 × atan(0.5 / fy))`。前端直接传递这些值，切换时的快照已在查看器坐标系中。
- 两档共用同一镜头。在 448 × 448 视口核对首、中、末帧的朝向和镜像，再验证手机横竖屏。更新导出器或查看器版本时复查坐标约定。没有可用位姿时报告相机错误。

### 4.3 场景清单

下例展示两档均就绪时的返回值。`schema_version` 标记接口结构，`revision` 只在同一任务新增可用模型时递增。新版本沿用已有档位的 URL、字节数和相机。客户端核对任务 ID、格式、档位和字节数，跳过过期响应。

```json
{
  "schema_version": 2,
  "job_id": "j_72ad",
  "revision": 2,
  "format": "sog",
  "sog_version": 3,
  "default_profile": "lite",
  "profiles": [
    {"id": "lite", "url": "/api/v1/jobs/j_72ad/assets/lite.sog", "count": 250000, "bytes": 3091391},
    {"id": "quality", "url": "/api/v1/jobs/j_72ad/assets/quality.sog", "count": 1000000, "bytes": 11816262}
  ],
  "camera": {
    "space": "playcanvas-world",
    "position": [-0.085677, 0.001657, 0.017315],
    "target": [-1.422685, -0.215859, 0.371005],
    "fov": 54.592445
  }
}
```

## 5. 任务接口与异常处理

所有相对路径使用前缀 `/api/v1`。任务归属于创建它的浏览器会话。文件下载经同一套归属校验，服务端仅允许访问清单列出的文件。

| 方法与路径 | 请求与响应 |
| --- | --- |
| `GET /session` | 上传前建立同源会话，返回 `204`。即使上传响应丢失，也能在同一会话下重试 |
| `GET /jobs` | 按创建时间倒序返回当前会话的任务摘要，包括 `created_ms`、`elapsed_ms`、状态和可用清单版本。无会话时返回空列表 |
| `POST /jobs` | `multipart/form-data` 的 `video` 字段和 `Idempotency-Key` 请求头。输入落盘并入队后返回 `202` 与 `{"job_id":"j_72ad","state":"queued"}` |
| `GET /jobs/{id}` | 返回 `job_id`、`state`、`updated_at`、`elapsed_ms` 及可选的 `queue_position`、`progress`。有结果时附 `manifest_url` 与 `manifest_revision`，部分失败附 `warning`，任务失败附 `error.code` 和 `error.message` |
| `GET /jobs/{id}/manifest.json` | 首档发布前返回 `409`，发布后返回第 4 节 JSON。轮询状态和清单使用 `Cache-Control: no-store` |
| `GET /jobs/{id}/assets/{profile}.sog` | 返回二进制流和 `Content-Length`，支持重新下载，无需再次推理 |

正常状态为 `queued → extracting → reconstructing → packing → ready`。前台每 2 秒查询，遇网络错误退避。`packing` 期间允许打开已经发布的轻量版，查看页继续轮询。`ready` 表示打包已结束且至少一档可用。若高清失败，保留版本 1 和轻量版，附 `warning.code = QUALITY_FAILED`。只有没有可用档位时才转入 `failed`。终态停止轮询，结果到期后转为 `expired`。

| 情况 | 处理方式 |
| --- | --- |
| 请求中断或重复提交 | 上传前为本次选择生成唯一键。相同会话和键的重试返回原任务。不同内容复用同一键返回 `409`。用户重新选片产生新键 |
| 视频无效或超限 | 按配置限制大小、时长和分辨率，检查实际编码与可解码性。返回 `413`、`415` 或 `422`，在手机上说明重拍或转码方法 |
| 帧不足、显存不足、轻量版打包失败 | 转入 `failed`，分别报告 `INSUFFICIENT_FRAMES`、`GPU_OOM`、`PACK_FAILED`。可用 16 帧配置另行重试显存失败的任务，记录配置变更 |
| 进程重启或写入中断 | 事务领取排队任务。重启时核对已发布清单，复用完整结果，保留可用轻量版并补做高清。无法恢复且无可用模型时报告 `WORKER_INTERRUPTED` |
| 无权访问或结果过期 | 跨会话统一返回 `404`。已过期任务对原会话返回 `410` 和 `expired`，提示重新提交 |

## 6. 代码组织与部署

以下为目标布局。`server/pipeline.py` 最多调度三个在途任务，抽帧最多并行两路，推理和打包各自遵循入队顺序。`data/jobs/` 保存 SQLite、输入和发布文件，帧、高斯属性、PLY 和位姿使用临时目录。HTTPS 部署、定时清理和资源限制见[公网部署说明](PUBLIC_DEPLOYMENT.zh-CN.md)。

```text
CV_project/
├── docs/                       # Design and course material
├── scripts/                    # Existing CLI, environment setup and benchmarks
├── patches/                    # Existing upstream adjustments
├── configs/                    # Paths, limits and profile budgets
├── web/src/                    # capture/, jobs/, viewer/, api/
├── server/                     # HTTP routes, job store, file access and cleanup
├── pipeline/                   # worker, extract, infer, pack, camera and validate
├── results/                    # Baselines and anonymized benchmark summaries
├── samples/                    # Small approved examples
└── data/                       # Runtime only, excluded from Git
    ├── jobs.sqlite3
    └── jobs/<job_id>/
        ├── input/video.mp4
        ├── frames/
        ├── raw/scene.ply
        ├── raw/classroom_poses.pt
        ├── metrics.json
        └── published/
            ├── manifest.json
            ├── lite.sog
            └── quality.sog
```

- **启动顺序**。将 [paths.example.env](../configs/paths.example.env) 中的示例值替换成实际路径并显式导出，先检查模型、权重和可用磁盘，再启动 worker、API 和 HTTPS 入口。前端构建时固定依赖版本并打包静态资源。
- **访问与数据**。采用同源会话 cookie，设置 `Secure`、`HttpOnly` 和 `SameSite`，校验写请求来源。服务端生成目录名，原始视频、相机参数、日志和权重都放在静态站点之外。部署配置控制队列长度与磁盘配额。
- **清理**。已入队的原视频长期保留在任务目录中，重建失败或任务过期后也不自动删除。处理结束后清理临时文件。浏览器将全部已发布档位写入 IndexedDB，回读并通过摘要校验后向 `/api/v1/jobs/{id}/stored` 提交确认，服务端释放模型。未确认的模型在完成 24 小时后清理。旧任务保留服务器原件。
- **观测**。每个任务记录阶段耗时、帧索引、原始和发布高斯数、输出字节、峰值显存及失败原因，不记录视频内容和会话凭据。大文件留在已忽略的 `data/` 下。

## 7. 开发顺序与验收

**先验证手机能打开真实模型。** 本机已有 `outputs/mobile-viewer-preview/` 下两份教室 SOG，文件未纳入 Git。新环境可按第 3、4 节生成模型和相机参数。[RGB](../samples/classroom_rgb.mp4) 和[深度](../samples/classroom_depth.mp4)视频仅用于离线对照。

| 里程碑 | 交付内容 | 通过条件 |
| --- | --- | --- |
| M1 · 真机查看 | Vue 查看组件、双档 SOG 样本、清单 | 首帧方向正确，切档保持视角，断网后当前场景仍可交互与复位 |
| M2 · 自动重建 | 任务接口、单卡 worker、双档打包 | 连续提交两段视频能排队完成，输出独立。重复请求不重复执行，错误输入和服务重启有明确结果 |
| M3 · 完整演示 | 手机采集、上传、恢复查询、下载、画质切换 | 同一台手机从新拍视频进入可交互场景，无需人工复制文件。断开并恢复下载不会重复重建 |
| M4 · 评估与交付 | 对比实验、真机录屏、英文说明、英文 PPT | 可复现实验设置与原始指标，展示采集、重建、查看和失败恢复。[课程汇报](https://cslinzhang.github.io/home/CV/CV.htm)覆盖背景、系统设计、算法、实验与参考文献，提交代码注释使用英文 |

### 怎么衡量效果

服务默认使用 K5b + F，输入上限为 80 帧。[实验设计](EXPERIMENT_DESIGN.zh-CN.md)和[双视频画质对照](../results/quality-vs-2fps.md)比较了原 2 fps、同帧数均匀采样与自适应选帧。

| 问题 | 实验方法 | 记录指标 |
| --- | --- | --- |
| 用户要等多久 | 同一片段和网络条件下，冷启动与热启动分别重复至少 3 次。手机从确认上传计时到首帧可交互，服务器分阶段独立计时 | 端到端中位数、上传、排队、加载权重、推理、导出、打包、下载和首帧耗时 |
| 压缩损失来自哪里 | 固定相机、画幅和渲染器。用同一份 DC 数据，先对比原始 PLY 与未剪枝编码，再比较 25 万和 100 万两档下的不同剪枝方法 | 实际字节、保留比例、PSNR、SSIM，附桌椅边缘和窗户局部截图。结果反映压缩保真度，重建精度需另用独立实拍视角评估 |
| 手机上是否流畅 | 优先在 Redmi K70 Pro 上测试，记录机型、浏览器、渲染尺寸和温度条件。各档位按同一轨迹移动 30 秒，排除静止和后台时间 | 交互 FPS、P95 帧耗时、首帧时间、崩溃或上下文丢失次数。内存无法可靠测量时标为不可用 |
| 每段视频需要多少帧 | 固定打包预算，在 31 帧和算法自选帧数下分别比较均匀采样与自适应选帧。[mem_test.py](../scripts/mem_test.py) 取前 N 帧，其历史数据仅用作资源参考 | 留出视角画质、场景覆盖、推理耗时、显存峰值、高斯数量和首次可交互时间 |

初始默认轻量版。根据真机结果决定是否调整高斯预算和渲染分辨率。保留每次测试的原始数据与参数，便于解释选型。
