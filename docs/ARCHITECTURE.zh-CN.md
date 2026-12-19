# Mobile 3DGS 项目架构

[English version](ARCHITECTURE.md) · [现有重建流程](../README.md) · [实验记录](../results/metrics.json)

> **设计阶段** ｜ 已有教室场景的离线重建记录和渲染样例。本文规划手机应用、任务服务、模型压缩和真机验收，尚未实现的功能均按设计描述。

**一次拍摄，一次上传，下载后在手机上自由查看。** 手机浏览器负责采集、上传、下载和渲染。服务器从视频估计相机位姿并生成 3D 高斯模型。场景打开后，用户改变视角时由手机 GPU 重绘，无需向服务器逐帧请求画面。

[选题 6](https://cslinzhang.github.io/home/CV/Projects/Mobile3DGS.htm)要求手机采集和手机查看，允许服务器计算，没有实时帧率门槛。本项目用一个可直接演示的标准验收本地渲染。**模型加载完成后切断网络，保持当前页面打开，仍可转动视角、平移、缩放并复位。** 离线重新打开页面、原生 App 和多服务器调度留作后续扩展。

## 1. 系统边界

```mermaid
flowchart TB
    subgraph Phone["Phone • Mobile browser"]
        Capture["Camera or gallery"]
        UI["Upload and job status"]
        View["Three.js + Spark • WebGL2"]
        Capture --> UI
    end
    subgraph Host["GPU server • One host"]
        API["FastAPI • HTTPS gateway"]
        Jobs[("SQLite • Jobs and ownership")]
        Raw[("Private files • Video, frames, PLY, poses")]
        Worker["One GPU worker • FFmpeg + AnySplat / VGGT"]
        Pack["Prune, encode and validate"]
        Files[("Published files • Manifest and splats")]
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
| 手机 Web 应用 | TypeScript、Vite、Three.js、Spark | 拍摄或选片、上传和查询进度、下载一个模型档位、处理触摸操作 |
| HTTP 服务 | FastAPI、Uvicorn | 管理会话、校验视频、创建任务、查询状态、授权下载 |
| 任务与文件 | SQLite、本机数据盘 | SQLite 保存任务状态、归属和结果索引，视频和模型保存在独立目录 |
| 重建进程 | 单 GPU、FFmpeg、AnySplat、VGGT-1B | 串行领取任务，联合估计位姿并生成高斯，保存原始结果 |
| 模型打包 | Python、NumPy、plyfile | 剪枝、转换格式、生成初始镜头、校验并发布结果 |
| 离线评估 | gsplat、真机浏览器 | 固定视角对比、采集加载和交互性能，支持答辩复现 |

首版部署在一台 GPU 主机上。HTTPS 入口提供静态网页，并将同源 `/api/v1/` 转发到 FastAPI。API 进程不加载模型，独立进程独占 GPU。单卡串行执行可以限制显存峰值，排队期间手机仍能查询状态。打包器由重建进程调用，也能从已有 PLY 单独运行。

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
    par Background processing
        W->>D: Extract frames and save PLY + poses
        W->>D: Pack, validate and publish scene
        W->>Q: Set ready or failed
    and Status updates
        loop Until terminal state
            P->>A: GET job status
            A->>Q: Read current state
            A-->>P: State and available actions
        end
    end
    alt Ready
        P->>A: GET manifest, then selected .splat
        A-->>P: Camera metadata and model bytes
        P->>P: Decode, render and handle touch locally
    else Failed
        P->>P: Show reason and recovery action
    end
```

### 手机上的三个页面

1. **采集页**。提供后置摄像头拍摄和相册选择两个入口。提示缓慢移动、保持画面重叠并将主体放在中央。预览视频后手动确认上传。首版先支持已验证过的 MP4/H.264 输入，其他编码给出明确提示。
2. **处理页**。上传时按字节显示百分比，服务端运行时显示实际阶段和耗时。浏览器保存 `job_id`，刷新或回到前台后恢复查询。网络中断只重试未完成的请求。
3. **查看页**。读取场景清单，默认仅下载轻量版。首帧从拍摄轨迹中的有效相机开始。单指转动视角、双指平移、捏合缩放，一键回到初始镜头。切换画质时保留当前相机并释放上一份模型的 GPU 资源。

候选渲染器 [Spark](https://sparkjs.dev/docs/overview/) 基于 Three.js 和 WebGL2，[SplatMesh](https://sparkjs.dev/docs/splat-mesh/) 支持加载 SPLAT。首版在目标手机上先验证兼容性。若显存吃紧，降低渲染分辨率或切回轻量版。WebGL2 不可用时显示兼容性提示，预渲染视频只作为可选预览。

## 3. 服务器重建流程

[教室实验](../results/metrics.json)使用 15.61 秒视频，按 2 FPS 取 31 帧，输入分辨率为 448 × 448。记录的模型加载耗时为 40.6 秒，前向推理为 3.68 秒，峰值显存为 13.25 GiB。产出 4,062,946 个高斯，原始 PLY 为 276,280,745 字节。这些是已有单次实验的数据，手机端延迟和流畅度需要另测。

| 阶段 | 复用与改造 |
| --- | --- |
| 环境准备 | 在部署时依次运行 [clone_anysplat.sh](../scripts/clone_anysplat.sh)、[setup_env.sh](../scripts/setup_env.sh)、[download_weights.sh](../scripts/download_weights.sh)。检查补丁、两套权重和 CUDA，服务启动后不再逐任务下载 |
| 抽帧 | 沿用 [extract_frames.sh](../scripts/extract_frames.sh)，在新目录中抽帧。检查视频旋转信息、解码结果和有效帧数。前端提示用户模型会对图像中心做方形裁切 |
| 推理 | 用 [run_infer.py](../scripts/run_infer.py) 从整段视频等间隔选择至多 31 帧，一次推理得到位姿和高斯。保存被选帧索引和实际配置，便于复现 |
| 打包 | 新增独立转换器，读取同一任务的 PLY 和相机参数，生成两个模型档位和场景清单。打包失败可复用原始结果 |
| 调试与评估 | [官方渲染脚本](../scripts/run_official_inference.sh)会重新推理，只用于离线对照。对外服务无需再生成 RGB 和深度视频 |

**复用现有命令。** 在 Linux 仓库根目录执行，`JOB` 指向服务端为该任务创建的绝对路径，输入已校验并保存。以下两条命令覆盖抽帧和重建。

```bash
bash scripts/extract_frames.sh "$JOB/input/video.mp4" "$JOB/frames" 2
FRAMES_DIR="$JOB/frames" envs/anysplat/bin/python scripts/run_infer.py \
  --frames 31 --out "$JOB/raw/scene.ply"
```

`--out` 能修改 PLY 路径，位姿文件仍固定写到同目录下的 `classroom_poses.pt`。必须对每个任务单独传入 `FRAMES_DIR` 和输出目录。首版以子进程调用，便于复现。后续若模型加载占主要耗时，再将推理提取为常驻进程内的函数，分别测量冷启动和热启动。

## 4. 手机模型与相机约定

### 4.1 从 PLY 到移动端模型

**保留原始 PLY 供重打包和评估，手机只接收选中的 `.splat`。** 项目将首版编码命名为 `splat32-v1`，采用[参考布局](https://github.com/antimatter15/splat/blob/main/convert.py)的 32 字节记录，无文件头，浮点数为小端序。首版配额可根据真机测试调整。

| 档位 | 最多保留的高斯数 | 满额文件大小 | 用途 |
| --- | ---: | ---: | --- |
| `lite` | 250,000 | 8,000,000 B | 默认首次打开，低内存设备回退 |
| `standard` | 500,000 | 16,000,000 B | 用户主动切换，比较细节 |
| 未剪枝对照 | 4,062,946 | 130,014,272 B | 按教室记录推算，仅作离线对照 |

这些数字来自 `32 × 高斯数`，不含网络开销和浏览器解码后的内存。实际数量取有效高斯数与预算中的较小值。

1. **核对输入。** 按属性名读取[当前导出器](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/ply_export.py)生成的 PLY，检查有限值和四元数范数，记录剔除数量。该版本默认只存球谐直流项（DC），避免重复降阶。
2. **建立剪枝基线。** 按不透明度降序选取前 K 个，相同得分按原始索引排序。再做分区剪枝实验，将场景划分为空间网格，按非空格分配保底名额，剩余按分数补齐，研究能否在同等大小下减少墙面和远处桌椅的空洞。记录网格参数和预算。
3. **编码。** 位置 12 字节，线性尺度 12 字节（对 `scale_0..2` 取指数），RGBA 和四元数各 4 字节。颜色用 `clamp(0.5 + 0.282095 × DC, 0, 1)`。该链路写出已映射的不透明度，检查范围后直接量化，不能照搬假定输入为 logit 的二次 sigmoid。将旋转按目标格式的 `w,x,y,z` 顺序归一化并量化。
4. **验证。** 先用已知朝向的非球形高斯和半透明色块核对四元数、颜色与透明度，再对同一相机下的未剪枝结果做对照。文件长度必须等于 `count × 32`，禁止发布空模型。

### 4.2 从拍摄视角打开场景

[位姿预测代码](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/anysplat.py)输出相机到世界矩阵 `C` 和归一化内参，[上游渲染器](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/decoder/decoder_splatting_cuda.py)在渲染时才取逆。保持高斯世界坐标不变，仅由服务端把 [OpenCV 相机轴](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/vggt/utils/pose_enc.py)转换为查看器参数。

- 从中间帧向两侧寻找可见高斯充足的有效视角。取 `position = C[:3,3]`，`forward = C[:3,2]`，`up = -C[:3,1]`。
- 取视野中央可见高斯的中位正深度 `d`，令 `target = position + d × forward`。使用相对场景单位。由归一化焦距计算 `fov_y_deg = degrees(2 × atan(0.5 / fy))`。
- 在 448 × 448 视口对照首、中、末帧，核对朝向、上下和左右。手机横竖屏切换时更新宽高比，复位时恢复清单镜头。缺少可用位姿时，调试页可临时按包围盒取景，正式任务报告相机错误。

### 4.3 场景清单

下例是接口示意，数值不代表实测结果。两种档位共享坐标和初始镜头。手机校验版本、档位、字节数后加载，未知格式提示升级。

```json
{
  "schema_version": 1,
  "job_id": "j_72ad",
  "format": "splat32-v1",
  "default_profile": "lite",
  "profiles": [
    {"id": "lite", "url": "/api/v1/jobs/j_72ad/assets/lite.splat", "count": 250000, "bytes": 8000000},
    {"id": "standard", "url": "/api/v1/jobs/j_72ad/assets/standard.splat", "count": 500000, "bytes": 16000000}
  ],
  "camera": {
    "space": "three-world",
    "position": [0, 0, 0],
    "target": [0, 0, 1],
    "up": [0, -1, 0],
    "fov_y_deg": 58
  }
}
```

## 5. 任务接口与异常处理

所有相对路径使用前缀 `/api/v1`。任务归属于创建它的浏览器会话。文件下载经同一套归属校验，服务端仅允许访问清单列出的文件。

| 方法与路径 | 请求与响应 |
| --- | --- |
| `POST /jobs` | `multipart/form-data` 的 `video` 字段和 `Idempotency-Key` 请求头。输入落盘并入队后返回 `202` 与 `{"job_id":"j_72ad","state":"queued"}` |
| `GET /jobs/{id}` | 返回 `job_id`、`state`、`updated_at`、`elapsed_ms`。成功时附 `manifest_url`，失败时附 `error.code` 和 `error.message` |
| `GET /jobs/{id}/manifest.json` | 已就绪时返回第 4 节的 JSON。处理中返回 `409` |
| `GET /jobs/{id}/assets/{profile}.splat` | 返回二进制流和 `Content-Length`，支持重新下载，无需再次推理 |

**正常状态**为 `queued → extracting → reconstructing → packing → ready`。上传和手机加载分别由浏览器显示。前台每 2 秒查询一次，遇到网络错误逐步延长间隔，到达 `ready`、`failed` 或 `expired` 后停止。服务端不估算模型推理百分比。

| 情况 | 处理方式 |
| --- | --- |
| 请求中断或重复提交 | 上传前为本次选择生成唯一键。相同会话和键的重试返回原任务。不同内容复用同一键返回 `409`。用户重新选片产生新键 |
| 视频无效或超限 | 按配置限制大小、时长和分辨率，检查实际编码与可解码性。返回 `413`、`415` 或 `422`，在手机上说明重拍或转码方法 |
| 帧不足、显存不足、打包失败 | 转入 `failed`，分别报告 `INSUFFICIENT_FRAMES`、`GPU_OOM`、`PACK_FAILED`。可用 16 帧配置另行重试显存失败的任务，记录配置变更 |
| 进程重启或写入中断 | SQLite 事务领取任务。单 worker 重启时保留排队项，核查中断任务，完整结果可恢复，否则标记 `WORKER_INTERRUPTED`。在同盘临时目录校验完全部文件后再原子改名，最后写入 `ready` |
| 无权访问或结果过期 | 跨会话统一返回 `404`。已过期任务对原会话返回 `410` 和 `expired`，提示重新提交 |

## 6. 代码组织与部署

以下为目标布局。`web/`、`server/`、`pipeline/` 和 `data/` 为规划新增目录。保留当前脚本入口，方便单独复现实验。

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
            ├── lite.splat
            └── standard.splat
```

- **启动顺序**。将 [paths.example.env](../configs/paths.example.env) 中的示例值替换成实际路径并显式导出，先检查模型、权重和可用磁盘，再启动 worker、API 和 HTTPS 入口。前端构建时固定依赖版本并打包静态资源。
- **访问与数据**。采用同源会话 cookie，设置 `Secure`、`HttpOnly` 和 `SameSite`，校验写请求来源。服务端生成目录名，原始视频、相机参数、日志和权重都放在静态站点之外。部署配置控制队列长度与磁盘配额。
- **清理**。建议在演示环境中，任务进入终态 24 小时后清理视频、中间文件与模型，清理前排除正在下载的文件。用于评估的授权样本单独保存。手机默认只在当前会话持有模型，用户主动保存到本地属于后续功能。
- **观测**。每个任务记录阶段耗时、帧索引、原始和发布高斯数、输出字节、峰值显存及失败原因，不记录视频内容和会话凭据。大文件留在已忽略的 `data/` 下。

## 7. 开发顺序与验收

**先验证手机能打开真实模型。** 当前仓库不包含原始视频、PLY 或位姿文件。[RGB 样例](../samples/classroom_rgb.mp4)和[深度样例](../samples/classroom_depth.mp4)只用于观察重建效果。优先取回同一次运行的 PLY 与位姿。若无法取回，用原片或新拍短视频重新执行第 3 节。

| 里程碑 | 交付内容 | 通过条件 |
| --- | --- | --- |
| M1 · 真机查看 | 独立转换器、轻量模型、清单、静态查看页 | 在目标手机上打开真实场景，首帧方向正确，断网后四种操作仍可用。该阶段可只发布 `lite` |
| M2 · 自动重建 | 任务接口、单卡 worker、双档打包 | 连续提交两段视频能排队完成，输出独立。重复请求不重复执行，错误输入和服务重启有明确结果 |
| M3 · 完整演示 | 手机采集、上传、恢复查询、下载、画质切换 | 同一台手机从新拍视频进入可交互场景，无需人工复制文件。断开并恢复下载不会重复重建 |
| M4 · 评估与交付 | 对比实验、真机录屏、英文说明、英文 PPT | 可复现实验设置与原始指标，展示采集、重建、查看和失败恢复。[课程汇报](https://cslinzhang.github.io/home/CV/CV.htm)覆盖背景、系统设计、算法、实验与参考文献，提交代码注释使用英文 |

### 怎么衡量效果

| 问题 | 实验方法 | 记录指标 |
| --- | --- | --- |
| 用户要等多久 | 同一片段和网络条件下，冷启动与热启动分别重复至少 3 次。手机从确认上传计时到首帧可交互，服务器分阶段独立计时 | 端到端中位数、上传、排队、加载权重、推理、导出、打包、下载和首帧耗时 |
| 压缩损失来自哪里 | 固定相机、画幅和渲染器。用同一份 DC 数据，先对比原始 PLY 与未剪枝编码，再比较 25 万和 50 万两档下的不同剪枝方法 | 实际字节、保留比例、PSNR、SSIM，附桌椅边缘和窗户局部截图。结果反映压缩保真度，重建精度需另用独立实拍视角评估 |
| 手机上是否流畅 | 优先在 Redmi K70 Pro 上测试，记录机型、浏览器、渲染尺寸和温度条件。各档位按同一轨迹移动 30 秒，排除静止和后台时间 | 交互 FPS、P95 帧耗时、首帧时间、崩溃或上下文丢失次数。内存无法可靠测量时标为不可用 |
| 少用输入帧有何代价 | 对同一完整视频等间隔取 8、16、24、31 帧，固定打包预算。[mem_test.py](../scripts/mem_test.py) 取前 N 帧，其历史数据仅用作资源参考 | 推理耗时、显存峰值、高斯数量和场景覆盖范围 |

真机体验决定默认档位。若 50 万档改善细节且交互稳定，可调整默认值。若 25 万档仍不稳定，优先下调渲染尺寸和高斯预算，再考虑分层加载。保留每次测试的原始数据及参数，便于解释选型。
