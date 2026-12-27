# Mobile 3DGS system architecture

[Mobile client](MOBILE_ARCHITECTURE.md) · [Chinese engineering notes](ARCHITECTURE.zh-CN.md) · [Existing pipeline](../README.md) · [Recorded metrics](../results/metrics.json)

> **Status** | The [web client](../web/README.md) and [local service](../server/README.md) have run the classroom upload through extraction, AnySplat, compression and interactive viewing in desktop Chrome. Native camera behavior and phone performance still need device checks.

**Capture once, upload once, then explore the downloaded scene on the phone.** The phone records a video and renders the result. The server estimates camera poses and reconstructs a 3D Gaussian scene. Once the scene has loaded, the phone GPU draws each new view without a network request.

[Project 6](https://cslinzhang.github.io/home/CV/Projects/Mobile3DGS.htm) calls for mobile capture and viewing, allows server computation and sets no minimum frame rate. Our acceptance test is simple. **After loading the scene, disconnect the phone and keep the page open. The user can still rotate the view, pan, zoom and reset the camera.** Offline page relaunch, native apps and multi-host scheduling are future extensions.

## 1. System boundaries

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

| Component | Proposed first release | Responsibility |
| --- | --- | --- |
| Mobile web app | Vue 3, TypeScript, Vite, SuperSplat Viewer | Capture or select a video, upload it, track progress, download one model profile and handle gestures |
| HTTP service | FastAPI, Uvicorn | Manage sessions, validate uploads, create jobs, report status and authorize downloads |
| Job and file storage | SQLite, local data volume | Store ownership, states and result references in SQLite and large files in per-job directories |
| Reconstruction worker | One GPU, FFmpeg, AnySplat, VGGT-1B | Claim jobs in order, jointly predict poses and Gaussians, and save the raw result |
| Model packer | Python, plyfile, Node.js, SplatTransform | Normalize PLY, derive the camera and publish decimated SOG profiles |
| Offline evaluation | gsplat, phone browser | Compare fixed views and measure loading and interaction for the presentation |

An frp tunnel forwards public TCP port 443 to Caddy on the GPU host. Caddy terminates HTTPS, manages the certificate and forwards requests over loopback to FastAPI for the static site and same-origin `/api/v1/`. A separate process holds the weights. Inference, pruning and WebGPU merges take turns on the GPU. CPU extraction, export and encoding can overlap another job's GPU work while the phone polls.

## 2. One reconstruction job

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

### Mobile screens

1. **Capture** offers the rear camera and a gallery picker. Guide the user to move slowly, maintain overlap and center the subject. Preview the clip and confirm upload. Start with MP4/H.264, the format used for the classroom run, and explain unsupported codecs.
2. **Processing** shows actual byte progress during upload, then the server stage and elapsed time. Store `job_id` to resume polling after a refresh or when the tab returns to the foreground. Retry only interrupted requests.
3. **Viewer** reads the manifest and loads the light profile at a recorded camera pose. Fly mode supports one-finger look, two-finger pan and pinch to move. Users can switch to orbit or reset. Preserve the camera and mode across quality changes and release the previous model's GPU resources.
4. **Library** saves job records by ID in the browser and syncs the current session’s history on entry. Filter by state, reopen progress or go directly to the viewer.

Mount [SuperSplat Viewer](https://developer.playcanvas.com/user-manual/supersplat/developers/viewer-api/) inside a Vue component with `createViewer`. Use WebGL2 for the initial local renderer. Open the light scene when available and download the detailed model only on selection. See the [mobile design](MOBILE_ARCHITECTURE.md) for capture, progress, component lifetime and switching recovery.

## 3. Server reconstruction pipeline

The [classroom experiment](../results/metrics.json) sampled 31 frames from 15.61 seconds of video at 2 FPS and used 448 × 448 images. It recorded 40.6 seconds to load the models, 3.68 seconds for inference and 13.25 GiB of peak GPU memory. The output contained 4,062,946 Gaussians in a 276,280,745-byte PLY. Phone latency and interactive performance still need separate measurements.

| Stage | Reuse and changes |
| --- | --- |
| Provisioning | Run [clone_anysplat.sh](../scripts/clone_anysplat.sh), [setup_env.sh](../scripts/setup_env.sh) and [download_weights.sh](../scripts/download_weights.sh) at deployment. Check the patch, both weight sets and CUDA before accepting jobs |
| Frame extraction | The [worker](../server/pipeline.py) analyzes 6 fps grayscale center crops. The [selector](../scripts/frame_selection.py) estimates the count from motion and selects views by dynamic programming with a minimum density when feasible. The worker exports only those source-resolution JPEGs and logs the selection |
| Inference | The [resident process](../server/inference.py) reads every selected image in order, up to 80. A single pass predicts poses and Gaussians |
| Packaging | Read matching PLY and poses, then publish profiles incrementally with SplatTransform. Reuse raw outputs for retries |
| Diagnostics | The [official rendering script](../scripts/run_official_inference.sh) runs inference again. Keep it for offline checks and omit RGB and depth video generation from the request path |

**Historical 2 fps baseline.** These Linux commands reproduce K0 in an isolated directory. For adaptive uploads use the [service instructions](../server/README.md#adaptive-keyframe-selection).

```bash
bash scripts/extract_frames.sh "$JOB/input/video.mp4" "$JOB/frames" 2
FRAMES_DIR="$JOB/frames" envs/anysplat/bin/python scripts/run_infer.py \
  --frames 31 --out "$JOB/raw/scene.ply"
```

The offline script writes `classroom_poses.pt` beside the PLY specified by `--out`. Online jobs have private input and output directories. The public and preview servers preload the model at startup. The API-only entry point loads it on first use. Later jobs reuse weights. The [CPU exporter](../server/prepare.py) writes canonical PLY directly with the original rotation, opacity and camera calculations.

## 4. Mobile asset and camera contract

### 4.1 From PLY to SOG

After one AnySplat pass the server derives the viewer camera from the full model. Above the Quality budget it runs [adaptive Gaussian pruning](../scripts/adaptive_pruning.py) on the canonical PLY using the ordered input images and predicted cameras. A failed pruning step falls back to the canonical PLY.

The [packer](../scripts/gaussian_packing.py) uses [SplatTransform](https://developer.playcanvas.com/user-manual/splat-transform/) to generate SOG v3. Starting from the validated input count, it shares complete merge generations through the last halving that still covers Quality. Both tiers use the same unquantized intermediate or the merge input if no round can be shared. Lite is published first. A failed shared branch retries from the original canonical PLY. The phone loads one profile at a time.

| Profile | Target Gaussians | Local sample bytes | Use |
| --- | ---: | ---: | --- |
| `lite` | 250,000 | 3,091,391 | Default view and recovery on constrained devices |
| `quality` | 1,000,000 | 11,816,262 | On-demand detail at the same viewpoint |
| Full model | 4,071,524 | 37,380,471 | Offline SOG encoding control |

These values come from an independent local run in `outputs/local-31/` with a 276,864,049-byte source PLY, separate from the historical record in Section 3. Read actual bytes for the manifest because SOG size varies by scene. If a budget exceeds the available count, keep all valid entries. Publish just one file if both results would be identical.

1. Read properties by name from the [pinned exporter](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/ply_export.py). Check finite values, scales and quaternion norms. For this AnySplat export, follow the local experiment by converting linear opacity to the standard PLY logit and undoing the exporter's quaternion permutation to match gsplat. Skip this conversion on canonical files.
2. Run the [two-step conversion](https://developer.playcanvas.com/user-manual/splat-transform/cli-reference/) in the private job directory. Use `--decimate-adaptive` to merge by local error, then encode SOG. Let the tool handle `opacity_linear` after decimation.
3. Validate decoding, actual counts and byte sizes for each profile. Publish immutable assets, atomically replace the manifest and then update the SQLite revision and state. Revision 1 lists only the light asset and revision 2 adds the detailed asset. Keep unverified files private.

```bash
# Example after pruning the classroom to 4,000,000 rows.
splat-transform pruned.ply --decimate-adaptive 1000000 common.ply
splat-transform common.ply --decimate-adaptive 250000 lite.ply
splat-transform --gpu cpu --sog-version 3 lite.ply lite.sog
# After publishing Lite, encode the exact 1M intermediate directly.
splat-transform --gpu cpu --sog-version 3 common.ply quality.sog
```

### 4.2 Camera coordinates and initial view

The [pose predictor](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/anysplat.py) returns a camera-to-world matrix `C` and normalized intrinsics. The [upstream renderer](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/decoder/decoder_splatting_cuda.py) inverts it at render time.

- Select a valid recorded view with good coverage. Take position `p = C[:3,3]`, forward direction `f = C[:3,2]` and median positive depth `d` of visible central Gaussians.
- For the locally tested SOG path and SuperSplat Viewer 1.44.0, the server uses `T(x,y,z) = (-x,-y,z)` to match the viewer's load-time axis transform. Set `position = T(p)` and `target = T(p + d × f)`. From the square input's normalized focal length compute `fov = degrees(2 × atan(0.5 / fy))`. Pass these values directly to the viewer. Camera snapshots already use viewer coordinates.
- Both profiles share one camera. Check first, middle and last views at 448 × 448 for orientation and mirroring, then test portrait and landscape on the phone. Recheck the coordinate convention when upgrading the exporter or viewer. Flag missing valid poses as camera errors.

### 4.3 Scene manifest

This example shows both profiles ready. `schema_version` identifies the contract. The per-job `revision` increases when a new profile becomes available. Keep existing URLs, byte counts and camera stable. Check job ID, format, profiles and lengths and discard stale responses.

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

## 5. Job API and recovery

Prefix all relative routes with `/api/v1`. Each job belongs to the browser session that created it. Apply the same ownership check to downloads and serve only files listed in the manifest.

| Method and path | Request and response |
| --- | --- |
| `GET /session` | Establish the browser session before POST and return `204`. The same session can retry even if the first upload response was lost |
| `GET /jobs` | Return job summaries for this session, newest first. Include `created_ms`, `elapsed_ms`, state and available manifest revision. Return an empty list without a session |
| `POST /jobs` | Send multipart field `video` and an `Idempotency-Key` header. After storing the input and queuing the job, return `202` and `{"job_id":"j_72ad","state":"queued"}` |
| `GET /jobs/{id}` | Return `job_id`, `state`, `updated_at`, `elapsed_ms` and optional `queue_position` and `progress`. Include `manifest_url` and `manifest_revision` once available, `warning` for partial failure or `error.code` and `error.message` on failure |
| `GET /jobs/{id}/manifest.json` | Return `409` before first publication, then the Section 4 JSON. Use `Cache-Control: no-store` for job status and manifest responses |
| `GET /jobs/{id}/assets/{profile}.sog` | Stream the binary file with `Content-Length`. A download retry reuses the published result |

Normal progression follows `queued → extracting → reconstructing → packing → ready`. Poll every two seconds in the foreground with backoff on network errors. While `packing`, open the published light model and continue polling from the viewer. At `ready` packaging has ended and at least one profile works. If the detailed asset fails, retain revision 1 and the light profile with `warning.code = QUALITY_FAILED`. Use `failed` only if no profile works. Stop polling on terminal states. Results later expire as `expired`.

| Condition | Recovery |
| --- | --- |
| Interrupted or duplicate submission | Generate a key per clip selection before uploading. Reuse the job for a retry from the same session with that key. Return `409` if its content differs. Give each new selection a fresh key |
| Invalid or oversized video | Enforce configurable size, duration and resolution limits. Check the codec and decoding. Return `413`, `415` or `422` with capture or conversion guidance |
| Insufficient frames, memory exhaustion or light-profile failure | Enter `failed` with `INSUFFICIENT_FRAMES`, `GPU_OOM` or `PACK_FAILED`. Permit a separate 16-frame retry after a memory failure and record the changed setting |
| Worker restart or partial writes | Claim jobs transactionally. Reconcile published manifests after restart. Reuse complete results and preserve a working light profile while resuming the detailed one. Report `WORKER_INTERRUPTED` if recovery fails without a usable asset |
| Denied or expired access | Return `404` across sessions. For an expired job return `410` with `expired` to its owner and offer resubmission |

## 6. Repository layout and deployment

This is the target structure. The scheduler in `server/pipeline.py` allows three active jobs, including up to two extractions. Inference and packaging each respect submission order. The service uses `data/jobs/` for SQLite, uploads and published models, and a temporary directory for frames, Gaussian attributes, PLYs and poses. See [deployment notes](PUBLIC_DEPLOYMENT.zh-CN.md) for HTTPS, resource limits and retention.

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

- **Startup.** Replace the example values in [paths.example.env](../configs/paths.example.env) and export the variables explicitly. Check model code, weights and free storage. Start the worker, API and HTTPS gateway. Pin frontend dependencies and bundle static assets at build time.
- **Access and data.** Use a same-origin session cookie with `Secure`, `HttpOnly` and `SameSite` and validate the origin of writes. Generate directories on the server. Keep raw video, poses, logs and weights outside the static site. Configure queue and disk limits.
- **Retention.** Keep accepted videos in their original job directories even after failure or expiry. Remove temporary processing data when the worker finishes. The browser stores all published profiles in IndexedDB. After verifying their digests, it posts a receipt to `/api/v1/jobs/{id}/stored` to release the server's models. Unclaimed models expire after 24 hours. Legacy jobs retain their server copies.
- **Observability.** Log stage timings, frame indices, source and published counts, bytes, peak GPU memory and failure reasons per job. Exclude video content and session credentials from logs. Keep large assets under the ignored `data/` tree.

## 7. Milestones and acceptance tests

**Start with a real scene on a phone.** Two classroom SOG files are available locally under `outputs/mobile-viewer-preview/` and excluded from Git. On another machine, follow Sections 3 and 4 to generate the assets and camera. Use the [RGB](../samples/classroom_rgb.mp4) and [depth](../samples/classroom_depth.mp4) clips for offline reference.

| Milestone | Deliverable | Acceptance test |
| --- | --- | --- |
| M1 · Device viewer | Vue viewer component, both SOG samples and manifest | Open at the correct orientation, preserve framing on a switch and interact and reset offline |
| M2 · Automated reconstruction | Job API, single-GPU worker and two profiles | Two clips finish in order in isolated directories. Repeated submissions reuse a job. Invalid inputs and worker restarts give explicit outcomes |
| M3 · Complete demo | Capture, upload, resume status, download and switch profiles | Go from a fresh recording to an interactive scene on one phone without copying files manually. A download interruption and retry reuse the reconstruction |
| M4 · Evaluation and delivery | Comparisons, device recording, English documentation and slides | Reproduce configurations and raw metrics. Show capture, reconstruction, interaction and recovery. Cover background, system design, algorithms, experiments and references in the [course presentation](https://cslinzhang.github.io/home/CV/CV.htm). Use English comments in submitted code |

### Evaluation protocol

The service defaults to K5b + F with an 80-view cap. The [experiment design](EXPERIMENT_DESIGN.md) and [paired results](../results/quality-vs-2fps.md) compare the original 2 fps baseline, matched uniform inputs and adaptive selection on two clips.

| Question | Method | Measurements |
| --- | --- | --- |
| How long does the user wait? | Repeat cold and warm runs at least three times each with the same clip and network conditions. Time upload confirmation to first interaction on the phone and individual stages on the server | Median total time plus upload, queue, model loading, inference, export, packing, download and first-frame timings |
| Where is quality lost? | Fix the cameras, viewport and renderer. Compare the DC-only PLY with unpruned encoded data, then compare pruning methods at 250k and 1M splats | Payload bytes, retained fraction, PSNR, SSIM and crops of desk edges and windows. This measures compression fidelity. Assess reconstruction accuracy separately with held-out real views |
| How smooth is interaction? | Prioritize the Redmi K70 Pro. Record device, browser, render dimensions and thermal conditions. Move along the same 30-second path per profile. Exclude idle and background time | Interactive FPS, P95 frame time, first-frame latency, crash and context-loss counts. Mark memory unavailable if measurement is unreliable |
| How many views does a clip need? | Compare adaptive selection with uniform sampling at 31 views and at the count selected for the clip. Hold the packing budget fixed. [mem_test.py](../scripts/mem_test.py) uses the first N frames, so its records are a resource reference only | Held-out view quality, scene coverage, inference time, peak GPU memory, Gaussian count and time to first interaction |

Start with the light profile. Use device measurements to tune Gaussian budgets and render dimensions. Retain the raw measurements and parameters for each run.
