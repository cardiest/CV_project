# Mobile 3DGS 手机端架构

[English version](MOBILE_ARCHITECTURE.md) · [项目总架构与接口](ARCHITECTURE.zh-CN.md) · [重建脚本](../README.md)

> **设计决策** ｜ 首版通过 HTTPS 网页访问。Vue 组件直接集成 SuperSplat Viewer。服务器运行 AnySplat 和 SplatTransform，手机只负责采集、传输和本地渲染。Android APK 为可选交付。

> **已实现** ｜ [查看页](../web/README.md) 使用本机两份教室 SOG。当前单页入口直接打开教室，使用 `classroom.ts` 中的静态场景数据。下表中的采集页、进度页和按任务查询清单的功能留待联调。

用户在手机上拍一段视频，预览后确认上传。页面依次显示上传进度和服务器处理阶段。轻量模型一旦就绪，用户就能进入场景。高清版生成后可以在**同一视角**切换两档，观察桌椅边缘、墙面和远处细节的变化。

## 1. 三个页面完成一次重建

| 页面 | 用户看到的内容 | 主要操作 |
| --- | --- | --- |
| 采集 `/` | 拍摄提示、系统相机与相册入口。选片后显示视频、时长和大小 | 拍视频、选视频、重拍、确认上传、取消上传 |
| 进度 `/jobs/:id` | 排队 → 抽帧 → 三维重建 → 压缩。标出当前步骤、已用时间和异常原因 | 轻量版就绪后打开场景，离开后可恢复查询 |
| 查看 `/jobs/:id/view` | 画布占满可用空间，底部为轻量 / 高清、复位、返回。显示当前模型的高斯数和文件大小 | 单指旋转、双指平移、捏合缩放、切档对比、复位 |

首屏只保留拍摄和选片入口。有未完成的任务时，额外显示“继续上次任务”。录像预览和上传进度复用采集页，收到 `202` 后才切到任务页。查看页使用独立的懒加载路由，横竖屏切换时更新画布尺寸和安全区，按钮放在画布手势区之外。

```mermaid
flowchart TB
    subgraph Phone["Phone · Vue 3"]
        C["CaptureView · Record or choose"] --> U["useUpload · Preview and upload"]
        U -->|202 + job_id| J["JobView · Stage and elapsed time"]
        J -->|First manifest| V["ViewerView · Profile selector"]
        V --> S["SplatViewer.vue · One canvas"]
        S --> G["PlayCanvas · WebGL2"]
    end
    subgraph Server["Server"]
        A["FastAPI · Same origin"]
        W["AnySplat + VGGT"]
        P["SplatTransform · Lite first"]
        A --> W --> P
        P -->|Publish SOG and manifest| A
    end
    U -->|POST video| A
    J <-->|Poll job| A
    V <-->|Poll while packing| A
    V <-->|Manifest and selected SOG| A
```

## 2. 技术栈与职责

| 层 | 选型 | 约束 |
| --- | --- | --- |
| 应用 | Vue 3、TypeScript、Vite、Vue Router | 采集页直接加载，查看页用 [动态导入](https://vuejs.org/guide/best-practices/performance.html#code-splitting)。路由刷新由服务器返回前端入口 |
| 界面 | Vant 4、CSS | 只引入用到的按钮、进度条、提示和弹层。视频预览用 `<video controls playsinline>` |
| 网络与状态 | Axios、Pinia | 一个同源 API 客户端，一个当前任务 store。使用 HTTP 轮询，不维持长连接 |
| 3DGS | `@playcanvas/supersplat-viewer` + `playcanvas` | `SplatViewer.vue` 独占一个 WebGL2 画布，复用查看器的相机控制。仅在查看页加载引擎和样式 |
| 服务器 | FastAPI、AnySplat、SplatTransform | 同一次重建生成不同高斯预算的 SOG v3 文件。手机无需下载 PLY、模型权重或压缩工具 |

```text
web/src/
├── router.ts
├── api/           jobs.ts, contracts.ts
├── stores/        job.ts
├── capture/       CaptureView.vue, useCapture.ts, useUpload.ts
├── jobs/          JobView.vue, JobProgress.vue, useJobStatus.ts
└── viewer/        ViewerView.vue, ProfilePicker.vue, SplatViewer.vue,
                   useProfile.ts, camera.ts
```

- **全局状态**仅保存任务 ID、阶段、进度、清单版本、可用档位和错误。`sessionStorage` 只保存恢复任务所需的 ID。刷新后用同一会话重新查询服务器。
- **页面资源**由创建它们的模块释放。录像 `File`、预览 URL、压缩模型 `Blob`、请求控制器和 Viewer 句柄留在组件或组合函数内。大对象不进入深层响应式状态。
- **首版范围**包括完成当前任务和查看结果。个人模型库、常驻离线缓存、后台断点续传、PWA 安装和 APK 按后续需求增加。

## 3. 调用相机与上传

### 3.1 系统相机优先

由两个可见按钮分别触发下面两个输入框。第一个提示浏览器使用后置摄像头录制，第二个打开文件选择器。

```html
<input type="file" accept="video/*" capture="environment">
<input type="file" accept="video/*">
```

[HTML Media Capture](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture) 的实际行为由浏览器和系统决定。若只弹出文件选择器或相机权限被拒绝，允许用户用系统相机拍完再选片。取消拍摄返回原页面，保留之前的有效选择。

- 拍摄前提示缓慢移动、保持相邻画面重叠和主体居中。选片后用 `URL.createObjectURL(file)` 本地预览，重拍、上传成功或离开时释放 URL。
- 首版以 MP4/H.264 为验证基线。文件选择器的类型过滤只能辅助选片。前端检查空文件和已知限制，服务器实际解码并校验编码、旋转方向、时长和分辨率。遇到 HEVC 或 MOV 等输入，按服务端能力提示转码或重拍。
- 如需 Android 安装包，用 Capacitor 复用页面。仅在原生端切换到 [Camera.recordVideo()](https://capacitorjs.com/docs/apis/camera#recordvideo) 获取 URI，适配为可上传文件。单独验证相机权限、文件读取、WebView 图形能力和跨源会话。浏览器路径独立可用。

### 3.2 上传百分比的含义

1. 用户确认后，通过 Axios 的 XHR 适配器发送 `POST /api/v1/jobs`。`FormData` 字段名为 `video`，浏览器生成 multipart 边界。每次选片生成 `Idempotency-Key`，相同提交重试时复用。
2. 用 [onUploadProgress](https://axios-http.com/docs/req_config) 的 `loaded / total` 显示请求体发送百分比和字节数。总量未知时只显示已发送字节。到 100% 后显示“等待服务器确认”，收到任务 ID 后再进入处理阶段。
3. 上传中禁用重复提交，允许 `AbortController` 中止传输。中止请求可能发生在服务端已接收之后，重试仍用原键。刷新前没有收到任务 ID 时，需要重新选择文件，首版不承诺恢复未发送的字节。

## 4. 服务器进度与提前查看

`useJobStatus` 在进度页和查看页共用。同一任务只保留一个轮询定时器。查询 `GET /api/v1/jobs/{id}`，前一次返回后等 2 秒再发下一次。切到后台暂停，回到前台或恢复联网时立即查一次。网络错误逐步退避，保留上次状态和“重新连接”入口。

| `state` | 展示 | 转场与动作 |
| --- | --- | --- |
| `queued` | 等待处理，有 `queue_position` 时显示队列位置 | 保留任务 ID |
| `extracting` | 提取视频帧，有确切总量时显示已完成帧数 | 仅用服务器上报的数值 |
| `reconstructing` | 估计相机位姿并重建场景，显示已用时间 | 单次前向推理期间使用不定进度条 |
| `packing` | 正在压缩轻量版或高清版。显示已发布档位数 | 一旦有 `manifest_url`，启用“查看轻量版”。进入查看页后继续查询高清进度 |
| `ready` | 已发布的档位可用 | 读取最终清单后停止轮询。高清失败时保留轻量版和提示 |
| `failed`、`expired` | 失败原因或结果已过期 | 停止轮询，按错误类型重试或重新拍摄 |

**例子**。服务器已用 48 秒，两个档位中有一个可用。此时可以查看轻量版。`1/2` 描述已发布的档位数，不能据此推算还需等待一半时间。

```json
{
  "job_id": "j_72ad",
  "state": "packing",
  "updated_at": "2026-12-19T08:00:00Z",
  "elapsed_ms": 48320,
  "progress": {"completed": 1, "total": 2, "unit": "profiles"},
  "manifest_url": "/api/v1/jobs/j_72ad/manifest.json",
  "manifest_revision": 1
}
```

`progress` 和 `queue_position` 可省略。`elapsed_ms` 从服务器接受任务开始计时。`manifest_revision` 增长时刷新清单，忽略旧响应。若清单版本已更新，采用较新的版本。刷新清单只更新可选项，不自动下载高清模型，也不打断正在浏览的视角。完整清单和发布顺序见[总架构第 4、5 节](ARCHITECTURE.zh-CN.md)。

## 5. SuperSplat Viewer 作为 Vue 组件

### 5.1 组件边界

- `ViewerView.vue` 接收场景数据，控制压缩档位、提示和复位按钮。`ProfilePicker.vue` 显示档位、大小和高斯数。接入服务器后，由任务路由加载场景清单。
- `useProfile.ts` 管理请求、进度、取消和回退。未命中页面缓存时，Axios 用 `responseType: 'blob'` 读取所选档位的 URL，校验 `blob.size === profile.bytes`。联调时 URL 由任务清单提供。
- `SplatViewer.vue` 的 `show(profile, blob, camera)` 创建对象 URL，首帧就绪才完成。组件还提供 `snapshot()`、`freeze()` 和 `zoom()`，通过 `lost` 事件报告图形上下文丢失，卸载时释放资源。

在懒加载的查看页内引入 [Viewer API](https://developer.playcanvas.com/user-manual/supersplat/developers/viewer-api/) 和样式。下面只展示挂载所需的参数。`container` 是已挂载且宽高非零的元素，`position`、`target`、`fov` 来自清单或切档时的快照。Blob URL 缺少文件后缀，需要显式提供 `contentFilename`。

```ts
import { createViewer } from '@playcanvas/supersplat-viewer/viewer'
import { defaultSettings } from '@playcanvas/supersplat-viewer/settings'
import '@playcanvas/supersplat-viewer/viewer.css'

const settings = defaultSettings()
settings.cameras[0].initial = { position, target, fov }
const viewer = await createViewer({
  container,
  settings,
  contentUrl: objectUrl,
  contentFilename: profile.id + '.sog',
  renderer: 'webgl',
  ui: false,
  noanim: true
})
```

`ui: false` 隐藏内置工具栏，由 Vue 显示少量操作按钮。首帧后进入 `orbit` 模式。`createViewer()` 返回句柄只表示初始化开始，先检查 `viewer.state.loaded`，再按需订阅 `loaded:changed`。收到首帧后才允许复位并确认当前档位。下载字节、Viewer 的 `progress:changed` 和首帧是三个独立信号，不能相加。

### 5.2 切档时保持同一视角

| 选择 | 首版目标 | 本地教室样本 | 行为 |
| --- | ---: | ---: | --- |
| 轻量 `lite` | 25 万个高斯 | 3.09 MB | 默认下载，优先保证可打开 |
| 高清 `quality` | 100 万个高斯 | 11.82 MB | 仅在用户选择时下载。未就绪时显示“生成中” |

这是同一场景在不同高斯数量下的对比。两档沿用同一坐标系、相机和画布分辨率。实际文件大小来自清单，表中数值只对应当前样本。两档只需一次重建。

```mermaid
sequenceDiagram
    actor User
    participant V as ViewerView
    participant API as FastAPI
    participant S as SplatViewer.vue
    User->>V: Select quality
    V->>API: GET quality.sog
    Note over V,S: Lite stays interactive during transfer
    alt Interrupted or cancelled
        V-->>User: Keep lite available
    else Valid bytes and current request
        V->>S: Switch to downloaded Blob
        S->>S: Save camera and destroy lite
        S->>S: Create quality with saved camera
        alt First frame rendered
            S-->>V: Commit quality and cache compressed files
        else Decode or graphics failure
            S->>S: Destroy failed instance and restore lite from memory
            S-->>V: Report fallback
        end
    end
```

1. 将待载入的 `pending` 与正在显示的 `active` 分开。新下载开始时保留当前画面，显示目标档位和下载进度。重选当前档位时取消切换。每次请求都有独立的 `AbortController`，忽略已取消的结果。
2. 下载完成且校验通过后锁住切换按钮，记录**此刻**的镜头。通过 `viewer.app` 获取主相机位置 `p`、单位前向 `f` 和 `fov`，用 `target = p + d × f` 恢复观察方向。`d` 优先取当前可用的对焦距离，取不到时使用初始镜头到目标的距离。该回退能保持画面方向，后续环绕中心可能有偏差。
3. 用上一帧遮住切换过程，销毁旧 Viewer 并撤销旧 URL，再挂载新 Viewer。只保留一个解码后的场景和一个画布。页面用 16 MiB 缓存已成功加载的压缩文件，足以保留两档教室 SOG。首次加载失败可重试，切档失败则用旧 Blob 和快照恢复。
4. **复位**使用当前 Blob 和场景初始镜头重新挂载，无需网络。内置 `resetCamera()` 会回到本次挂载的起始快照，该快照可能来自上次切档。
5. 页面卸载时取消轮询和下载，解绑监听，调用 `destroy()`，撤销对象 URL 并释放引用。若异步创建在退出后才完成，立即销毁返回的过期实例。

## 6. 异常与验收

| 情况 | 页面应如何响应 |
| --- | --- |
| 上传失败或服务器拒绝视频 | 保留预览，网络错误可重试。`413 / 415 / 422` 分别提示缩小视频、更换编码或重新拍摄 |
| 用户刷新或临时离线 | 通过 ID 恢复任务进度。已加载场景继续交互。未下载档位提示需要联网。`404 / 410` 提示会话无权访问或结果已过期 |
| 高清包生成失败、下载中断或文件不完整 | 保留轻量版。只重试可恢复的请求，首版不在手机上重建或重新压缩 |
| WebGL2 不可用、首帧超时或上下文丢失 | 明确提示原因，停止等待。释放失效实例，允许重试轻量版。若需降低分辨率，应标明变化，避免把渲染分辨率差异算作压缩损失 |

**已有证据。** 本地 31 帧教室实验使用 SuperSplat Viewer 1.44.0、PlayCanvas 2.25.0、SplatTransform 3.13.1。样本位于本机 `outputs/mobile-viewer-preview/`，未纳入 Git。可在 `web/` 运行 `npm test` 复现[查看页测试](../web/tests/viewer.spec.ts)。

**开发与验收顺序**

- [x] **查看页。** 桌面 Chrome 触屏模拟中旋转、捏合后切档 10 次，位置、方向和视场角一致。两档各下载一次，断网后可切换、操作与复位。测试覆盖下载取消、损坏文件回退、图形上下文丢失和小屏横竖屏。
- [ ] **真机查看。** 检查触控、连续切档的内存变化、图形资源回收与温升。
- [ ] **再做采集和进度。** 在 Android Chrome 真机上验证拍摄、取消、选片、重拍、上传和失败重试。检查首页没有加载 PlayCanvas、Viewer 或 SOG。上传完成与服务器确认分开显示。
- [ ] **最后联调。** 同一台手机从拍摄走到显示。轻量版先打开，高清版随后可选。检查刷新、后台恢复、切档中断和过期。网络记录应显示一次重建、无高清预取、切档不重新上传。
- [ ] **记录性能。** 优先使用 Redmi K70 Pro，记录浏览器、画布尺寸、首帧时间、切档时间、30 秒同轨迹交互 FPS 和 P95 帧耗时。按真机结果调整预算，保留两档原始数据。
