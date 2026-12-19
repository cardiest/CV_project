# Mobile 3DGS 手机端架构

[English version](MOBILE_ARCHITECTURE.md) · [项目总架构与接口](ARCHITECTURE.zh-CN.md) · [重建脚本](../README.md)

> **设计决策** ｜ 首版通过 HTTPS 网页访问。Vue 组件直接集成 SuperSplat Viewer。服务器运行 AnySplat 和 SplatTransform，手机只负责采集、传输和本地渲染。Android APK 为可选交付。

> **已实现** ｜ [手机端](../web/README.md)首页提供拍摄和选片，确认后通过[任务服务](../server/README.md)上传。进度页和查看页共享状态查询。独立教室示例使用 `/jobs/classroom/view`，新任务只加载自己清单中的模型。

用户在手机上拍一段视频，预览后确认上传。页面依次显示上传进度和服务器处理阶段。轻量模型一旦就绪，用户就能进入场景。高清版生成后可以在**同一视角**切换两档，观察桌椅边缘、墙面和远处细节的变化。

## 1. 手机端页面

| 页面 | 用户看到的内容 | 主要操作 |
| --- | --- | --- |
| 采集 `/` | 拍摄提示、系统相机与相册入口。选片后显示视频、时长和大小 | 拍视频、选视频、重拍、确认上传、取消上传 |
| 进度 `/jobs/:id` | 排队 → 抽帧 → 三维重建 → 压缩。标出当前步骤、已用时间和异常原因 | 轻量版就绪后打开场景，离开后可恢复查询 |
| 任务仓库 `/library` | 本机任务按创建时间倒序排列，包含文件名或场景编号、处理时长、状态 | 筛选处理中、已完成和异常，恢复进度或打开模型 |
| 查看 `/jobs/:id/view` | 画布占满可用空间，底部为轻量 / 高清、复位、返回。显示当前模型的高斯数和文件大小 | 单指转向、双指平移、捏合进退、切换自由与环绕、切档对比、复位 |

首页和进度页都可进入任务仓库。通过仓库继续查看历史任务，点仓库右上角的“新建任务”返回采集页。录像预览和上传进度复用采集页，收到 `202` 后才切到任务页。查看页使用独立的懒加载路由，横竖屏切换时更新画布尺寸和安全区，按钮放在画布手势区之外。

```mermaid
flowchart TB
    subgraph Phone["Phone · Vue 3"]
        C["CaptureView · Record or choose"] --> U["useUpload · Preview and upload"]
        U -->|202 + job_id| J["JobView · Stage and elapsed time"]
        C --> L["LibraryView · Local history"]
        L -->|Resume or view| J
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
    L <-->|GET jobs for this session| A
    V <-->|Poll while packing| A
    V <-->|Manifest and selected SOG| A
```

## 2. 技术栈与职责

| 层 | 选型 | 约束 |
| --- | --- | --- |
| 应用 | Vue 3、TypeScript、Vite、Vue Router | 采集页直接加载，查看页用 [动态导入](https://vuejs.org/guide/best-practices/performance.html#code-splitting)。路由刷新由服务器返回前端入口 |
| 界面 | Vant 4、CSS | 只引入用到的按钮、进度条、提示和弹层。视频预览用 `<video controls playsinline>` |
| 网络与状态 | Axios、Pinia | 同源 API，当前任务和本地仓库分别管理。HTTP 轮询复用 TCP 连接 |
| 3DGS | `@playcanvas/supersplat-viewer` + `playcanvas` | `SplatViewer.vue` 独占一个 WebGL2 画布，复用查看器的相机控制。仅在查看页加载引擎和样式 |
| 服务器 | FastAPI、AnySplat、SplatTransform | 同一次重建生成不同高斯预算的 SOG v3 文件。手机无需下载 PLY、模型权重或压缩工具 |

```text
web/src/
├── router.ts
├── api/           jobs.ts
├── stores/        job.ts, library.ts
├── capture/       CaptureView.vue, useCapture.ts, useUpload.ts
├── jobs/          JobView.vue, LibraryView.vue, useJobStatus.ts
└── viewer/        ViewerView.vue, ProfilePicker.vue, SplatViewer.vue,
                   useProfile.ts, camera.ts
```

- **任务恢复**用 `sessionStorage` 保存当前标签页的任务 ID。`localStorage` 按 `splatcam.job.v1.<id>` 保存每个任务的文件名、大小、创建时间、状态、耗时和清单版本。收到 `202` 时写入，后续每次状态查询更新。存储不可用时保留内存记录。
- **任务仓库**先显示本地记录，再通过 `GET /api/v1/jobs` 按 ID 合并当前会话的旧任务。旧记录缺少文件名时用场景编号。前台有未完成任务时每 5 秒同步，失败时保留记录并在 15 秒后重试。原会话失效后，本机记录仍可见，但下载需有效会话。清除站点数据会删除本地记录和会话。
- **页面资源**由创建它们的模块释放。录像 `File`、预览 URL、压缩模型 `Blob`、请求控制器和 Viewer 句柄留在组件或组合函数内。大对象不进入深层响应式状态。
- **本地模型**由 `stores/models.ts` 在任务完成或仓库同步时写入 IndexedDB。清单和所有已发布的 SOG 在同一事务提交，HTTPS 下回读并逐档核验 SHA-256，再向服务器确认。旧任务在打开时保存，保留服务器原件。生产构建额外缓存页面和渲染器以供离线重开。清除站点数据会删除本机模型，详见[公网部署说明](PUBLIC_DEPLOYMENT.zh-CN.md)。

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

1. 用户确认后，先通过 `GET /api/v1/session` 建立会话，再通过 Axios 的 XHR 适配器发送 `POST /api/v1/jobs`。`FormData` 字段名为 `video`，浏览器生成 multipart 边界。每次选片生成 `Idempotency-Key`，相同提交重试时复用。
2. 用 [onUploadProgress](https://axios-http.com/docs/req_config) 的 `loaded / total` 显示请求体发送百分比和字节数。总量未知时只显示已发送字节。到 100% 后显示“等待服务器确认”，收到任务 ID 后再进入处理阶段。
3. 上传中禁用重复提交，允许 `AbortController` 中止传输。中止请求可能发生在服务端已接收之后，重试仍用原键。刷新前没有收到任务 ID 时，需要重新选择文件，首版不承诺恢复未发送的字节。
4. 显示浏览器估计的发送速率。连续 8 秒没有进度时显示停顿时长和独立的 `X-Upload-Id`，60 秒没有进度或确认时停止等待并保留选片。重试使用新上传编号和原提交键。用上传编号查询 `data/jobs/access.log`，比对 `first_bytes`、每 5 秒接收量、`body_complete` 或 `disconnected`、拷贝耗时、校验耗时和入队结果。

## 4. 服务器进度与提前查看

`useJobStatus` 在进度页和查看页共用。同一任务只保留一个轮询定时器。查询 `GET /api/v1/jobs/{id}`，前一次返回后等 2 秒再发下一次。切到后台暂停，回到前台或恢复联网时立即查一次。

首次短暂失败在 700 毫秒后静默重试。连续失败、设备离线或单次失败耗时达到 10 秒时显示原因和手动重试，自动重试间隔从 2 秒逐步增加至 30 秒。进度页保留最近 8 条异常，区分任务状态和模型清单。用请求编号 `X-Poll-Id` 在 `data/jobs/access.log` 查对应的路由、状态码和响应头耗时。只有任务接口返回 404 或 410 才标记不可访问，清单暂时失败时仍可浏览已打开的模型。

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

`progress` 和 `queue_position` 可省略。`elapsed_ms` 从服务器接受任务开始计时。`manifest_revision` 增长时刷新清单，忽略旧响应。完成时在后台保存模型，当前视角和显示档位保持不变。完整清单和发布顺序见[总架构第 4、5 节](ARCHITECTURE.zh-CN.md)。

## 5. SuperSplat Viewer 作为 Vue 组件

### 5.1 组件边界

- `ViewerView.vue` 接收场景数据，控制压缩档位、提示和复位按钮。`ProfilePicker.vue` 显示档位、大小和高斯数。任务路由加载清单，更新档位时保留当前画布。
- `useProfile.ts` 管理请求、进度、取消和回退。未命中页面缓存时，Axios 用 `responseType: 'blob'` 读取清单中所选档位的 URL，校验 `blob.size === profile.bytes`。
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

`ui: false` 隐藏内置工具栏，由 Vue 显示少量操作按钮。首帧后默认进入 `fly` 自由模式。捏合沿视线进退，可以穿过原焦点，双指平移幅度不随到焦点的距离缩小。右侧可切换到 `orbit` 环绕模式，适合围绕物体旋转。切档保留模式和视角。`createViewer()` 返回句柄只表示初始化开始，先检查 `viewer.state.loaded`，再按需订阅 `loaded:changed`。收到首帧后才允许复位并确认当前档位。下载字节、Viewer 的 `progress:changed` 和首帧是三个独立信号，不能相加。

### 5.2 切档时保持同一视角

| 选择 | 首版目标 | 本地教室样本 | 行为 |
| --- | ---: | ---: | --- |
| 轻量 `lite` | 25 万个高斯 | 3.09 MB | 默认下载，优先保证可打开 |
| 高清 `quality` | 100 万个高斯 | 11.82 MB | 生成后随新任务保存。内置示例按需下载 |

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

- [x] **查看页。** 桌面 Chrome 触屏模拟中旋转、捏合后切档 10 次，位置、方向和视场角一致。两档各下载一次，断网后可切换、操作与复位。测试覆盖下载取消、损坏文件回退、图形上下文丢失和小屏横竖屏。自由模式下实测可越过原焦点后继续双指平移，切换至高清后保持模式和视角。
- [ ] **真机查看。** 检查触控、连续切档的内存变化、图形资源回收与温升。
- [x] **采集和进度。** [浏览器测试](../web/tests/mobile.spec.ts)覆盖两个输入入口、取消与重新选片、限速上传、中断重试、等待服务器确认和恢复查询。生产首页未请求 PlayCanvas、Viewer 或 SOG。桌面 Chrome 实传 40.79 MB 教室视频，单次服务器用时 158 秒，完成两档发布。实测仅限本机。
- [x] **仓库和重试。** 浏览器测试覆盖旧任务导入、状态过滤、关闭页面后重开、接口离线时读取本地记录、一次查询失败后静默恢复和错误编号。
- [ ] **最后联调。** 同一台手机从拍摄走到显示。轻量版先打开，高清版随后可选。检查刷新、后台恢复、切档中断和过期。确认只执行一次重建，本地保存后离线重开可切档。
- [ ] **记录性能。** 优先使用 Redmi K70 Pro，记录浏览器、画布尺寸、首帧时间、切档时间、30 秒同轨迹交互 FPS 和 P95 帧耗时。按真机结果调整预算，保留两档原始数据。

### 本机进度查询排查记录（第一轮）

2026-12-19 在 Windows 上观察到短时间内新建 IPv4 连接失败。旧版 Vite 代理关闭每次查询的连接，前端一次失败就显示重连。重建在服务器独立运行，进度查询失败期间仍能发布模型。原测试期间未开启 HTTP 访问日志，无法把手机每次提示与本机故障逐一对应。

| 本机对照 | 结果 |
| --- | --- |
| 重建期间每 2 秒查询同一任务，直连 8016 与旧版 4173 同时采样 | 直连 59/59 成功，最长 4.6 毫秒。旧代理地址 48/59 成功，11 次在建立连接时返回 `EACCES` |
| 同一开发代理的会话接口，每轮同时比较新建连接和复用连接 | 新建 47/52 成功，复用同一条连接 52/52 成功 |
| 本机只申请端口，不发送 HTTP 请求 | IPv4 回环临时端口 22/90 次返回 `WinError 10013`。同轮固定端口及 IPv6 回环临时端口各成功 90/90 次 |
| 新版 4173 经本机局域网地址，每 2 秒查询一次任务列表 | 同一连接成功 60/60 次，最长 13 毫秒。未覆盖真机 Wi-Fi |
| 补充检查 IPv6 回环页面访问 | Chrome 首次连接 `[::1]` 时也曾出现 `ERR_NETWORK_ACCESS_DENIED` |

Vite 开发与预览代理都已启用连接复用。首次建连和空闲后重新建连仍可能受系统影响。再次遇到提示时，先对照进度页的连接记录与 API 日志。查不到对应路由和编号时，检查请求到达 API 之前的链路。若状态和清单都返回 200，检查响应传输及清单校验。重建本身的错误见对应任务目录内的 `worker.log`。

### 热点与视频上传复查

手机连接电脑热点时，优先使用热点虚拟网卡的 IPv4 地址，例如 `http://192.168.137.1:4173/`。当前用 [server.preview](../server/preview.py) 在 4173 直接提供静态网站和 API，保留回环 8016 供开发使用。两个监听端口共用同一个任务队列。启动命令见[服务器说明](../server/README.md)。换地址时浏览器会话与本地仓库会分开，旧任务仍从原地址访问。

| 2026-12-19 本机对照 | 观察结果 |
| --- | --- |
| 热点开启、短暂关闭、恢复，分别测试本机端口绑定 | 开启时 IPv4 TCP 和 UDP 在 62167–64142 区间的采样点被拒，关闭后恢复，重开后受影响区间变为 61295–63270。两段均与默认动态端口范围重合 |
| 调整前后各 270 轮 IPv4 TCP 自动端口绑定 | 回环、通配、热点与 WLAN 四种地址各从 34 次报错降至 0 次。新版 4173 另测 90 次新连接均返回 HTTP 200 |
| 旧版手机上传 | 请求约 325 秒后返回 HTTP 400，未入队。期间观察到热点接收和服务进程写入停顿。旧日志无法确定最后成功接收的字节位置和中断原因 |
| 新版隔离队列上传 40.79 MB 教室视频 | 本机回环约 149 毫秒收全请求体，复制约 38 毫秒，校验约 89 毫秒，约 320 毫秒返回 HTTP 202。测试替换了 GPU 调度，未测真机无线吞吐量 |

这台 Windows 主机把 TCP 动态端口持久调整到 49152–60999。仅执行 IPv4 命令，复核 IPv6 TCP 也同步变化。此设置缩小系统可分配的 TCP 端口池，可用 `netsh interface ipv4 show dynamicportrange protocol=tcp store=persistent` 查看。UDP 未调整，仍可观察到绑定被拒。热点重开后占用区间会变化，此设置仅适用于已测环境。项目启动脚本不修改任何系统端口配置。

仅当需要在这台主机上恢复之前的 TCP 范围时，在管理员终端执行以下命令，然后检查 IPv4 和 IPv6 的当前值与持久值。

```powershell
netsh interface ipv4 set dynamicportrange protocol=tcp startport=49152 numberofports=16384 store=persistent
```

### 如何定位上传慢

先检查同一上传编号的 `start`、`first_bytes`、`receiving` 和 `body_complete`。计速时排除取消后未关闭连接的空闲时间。服务端现在连续 75 秒等不到下一段请求体就返回 HTTP 408 并关闭连接。只要持续接收，上传总时长可超过 75 秒。

实机使用热点直连时，曾在 180 秒内只收到 9.20 MB，平均约 50 KiB/s。手机显示 26% 时，服务器也已收到约 26%。同一连接持续传输，在最后两分钟内热点网卡总接收量增加 8.12 MB，应用收到 7.30 MB 请求体，进程使用 0.44 秒 CPU。网卡统计含其他流量和协议开销，差值不能直接解释为丢包。现有证据把慢速范围缩小到手机发送和网络接收阶段，仍需单独比较无线网络与浏览器。

用 `server.preview` 启动服务后，在手机上打开同一地址下的 [测速页源码](../web/public/network.html) 对应路径 `/network.html`。点击“开始测速”，分别比较延迟、下载、普通上传和表单上传。每次用约 1.5 MiB 随机数据，不访问手机媒体文件。服务器把结果记入 `data/jobs/access.log` 的 `link_test` 行。

本次手机实测往返延迟中位数 9 ms，512 KiB 下载耗时 180 ms，约 2.91 MB/s。服务端接收等量普通请求体用了 2.98 秒，约 176 KB/s。表单用了 3.46 秒，约 152 KB/s。两种方式都慢，优先对照手机上行与热点网络。页面按端到端耗时计速，服务器按读取请求体耗时计速，两者会有差异。

| 对照结果 | 下一步 |
| --- | --- |
| 两种上传都慢 | 在手机和电脑间换一条网络路径，优先用独立路由器的同一局域网或 USB 网络共享。改用电脑在新网卡上的 IPv4 地址和端口 4173 复测 |
| 普通上传快，表单上传明显慢 | 在同一网络用另一款浏览器复测，排查浏览器或表单发送路径 |
| 两种短上传都快，长视频仍慢 | 用本地短片和长片分别测试，检查长时间发送是否降速，记录首次停顿时间。短测不能代表持续吞吐量 |
| 请求体已经完整收到，确认仍慢 | 检查 `copy_ms`、`validate_ms` 和任务入队日志 |
