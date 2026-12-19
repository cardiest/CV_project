# Mobile 3DGS system architecture

[Chinese engineering notes](ARCHITECTURE.zh-CN.md) · [Existing pipeline](../README.md) · [Recorded metrics](../results/metrics.json)

> **Design proposal** | The repository contains an offline classroom reconstruction record and rendered samples. The phone app, job service, mobile asset packer and device tests are planned work.

**Capture once, upload once, then explore the downloaded scene on the phone.** The phone records a video and renders the result. The server estimates camera poses and reconstructs a 3D Gaussian scene. Once the scene has loaded, the phone GPU draws each new view without a network request.

[Project 6](https://cslinzhang.github.io/home/CV/Projects/Mobile3DGS.htm) calls for mobile capture and viewing, allows server computation and sets no minimum frame rate. Our acceptance test is simple. **After loading the scene, disconnect the phone and keep the page open. The user can still rotate the view, pan, zoom and reset the camera.** Offline page relaunch, native apps and multi-host scheduling are future extensions.

## 1. System boundaries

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

| Component | Proposed first release | Responsibility |
| --- | --- | --- |
| Mobile web app | TypeScript, Vite, Three.js, Spark | Capture or select a video, upload it, track progress, download one model profile and handle gestures |
| HTTP service | FastAPI, Uvicorn | Manage sessions, validate uploads, create jobs, report status and authorize downloads |
| Job and file storage | SQLite, local data volume | Store ownership, states and result references in SQLite and large files in per-job directories |
| Reconstruction worker | One GPU, FFmpeg, AnySplat, VGGT-1B | Claim jobs in order, jointly predict poses and Gaussians, and save the raw result |
| Model packer | Python, NumPy, plyfile | Prune, encode, select a starting camera, validate and publish assets |
| Offline evaluation | gsplat, phone browser | Compare fixed views and measure loading and interaction for the presentation |

Deploy on one GPU host. An HTTPS gateway serves the static app and proxies same-origin `/api/v1/` requests to FastAPI. Keep model weights out of the API process. A separate worker runs one GPU job at a time to bound peak memory while the phone can still poll. The worker calls the packer, which can also run independently on an existing PLY.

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

### Three screens on the phone

1. **Capture** offers the rear camera and a gallery picker. Guide the user to move slowly, maintain overlap and center the subject. Preview the clip and confirm upload. Start with MP4/H.264, the format used for the classroom run, and explain unsupported codecs.
2. **Processing** shows actual byte progress during upload, then the server stage and elapsed time. Store `job_id` to resume polling after a refresh or when the tab returns to the foreground. Retry only interrupted requests.
3. **Viewer** reads the manifest and fetches only the light profile by default. Open at a valid camera on the recorded path. Support one-finger rotation, two-finger pan, pinch zoom and reset. Preserve the camera across quality changes and release the previous model's GPU resources.

The proposed renderer, [Spark](https://sparkjs.dev/docs/overview/), uses Three.js and WebGL2. Its [SplatMesh](https://sparkjs.dev/docs/splat-mesh/) supports SPLAT input. Test it on the target phone first. Under memory pressure, lower the render resolution or switch to the light profile. Explain WebGL2 incompatibility and offer an optional video preview when available.

## 3. Server reconstruction pipeline

The [classroom experiment](../results/metrics.json) sampled 31 frames from 15.61 seconds of video at 2 FPS and used 448 × 448 images. It recorded 40.6 seconds to load the models, 3.68 seconds for inference and 13.25 GiB of peak GPU memory. The output contained 4,062,946 Gaussians in a 276,280,745-byte PLY. Phone latency and interactive performance still need separate measurements.

| Stage | Reuse and changes |
| --- | --- |
| Provisioning | Run [clone_anysplat.sh](../scripts/clone_anysplat.sh), [setup_env.sh](../scripts/setup_env.sh) and [download_weights.sh](../scripts/download_weights.sh) at deployment. Check the patch, both weight sets and CUDA before accepting jobs |
| Frame extraction | Run [extract_frames.sh](../scripts/extract_frames.sh) in a fresh output directory. Check orientation metadata, decoding and usable frame count. Explain the square center crop during capture |
| Inference | Use [run_infer.py](../scripts/run_infer.py) to sample up to 31 views across the entire clip. One pass predicts poses and Gaussians. Log selected indices and effective settings |
| Packaging | Add a standalone converter that reads matching PLY and camera files, builds two profiles and publishes the manifest. Reuse raw outputs if packaging fails |
| Diagnostics | The [official rendering script](../scripts/run_official_inference.sh) runs inference again. Keep it for offline checks and omit RGB and depth video generation from the request path |

**Existing commands.** Run from the repository root on Linux. `JOB` denotes an absolute directory created by the server for one job with a validated input. These commands cover extraction and reconstruction.

```bash
bash scripts/extract_frames.sh "$JOB/input/video.mp4" "$JOB/frames" 2
FRAMES_DIR="$JOB/frames" envs/anysplat/bin/python scripts/run_infer.py \
  --frames 31 --out "$JOB/raw/scene.ply"
```

`--out` changes the PLY path. The script still writes `classroom_poses.pt` beside the PLY, so each job needs its own `FRAMES_DIR` and output directory. Start with subprocesses for reproducibility. If loading dominates latency, extract an inference function and keep the model resident in the worker. Measure cold and warm runs separately.

## 4. Mobile asset and camera contract

### 4.1 Converting PLY to a mobile asset

**Keep the source PLY for repacking and evaluation. Send only the selected `.splat` file to the phone.** This project names its first encoding `splat32-v1`. It follows the [reference layout](https://github.com/antimatter15/splat/blob/main/convert.py) with headerless 32-byte records and little-endian floats. Adjust the initial budgets after device tests.

| Profile | Gaussian cap | Bytes at cap | Use |
| --- | ---: | ---: | --- |
| `lite` | 250,000 | 8,000,000 | Default on first open and fallback under memory pressure |
| `standard` | 500,000 | 16,000,000 | Optional detail view |
| Unpruned control | 4,062,946 | 130,014,272 | Offline estimate from the recorded classroom count |

These are calculated payloads of `32 × count` bytes. Network overhead and decoded memory are separate costs. Use the smaller of the valid count and profile budget.

1. **Validate input.** Read properties by name from the [pinned exporter](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/ply_export.py). Check finite values and quaternion norms and log any rejections. The default export already retains only the constant spherical harmonic term (DC).
2. **Establish a pruning baseline.** Select the top K by opacity with source index as a tie breaker. Compare against a spatial grid that reserves slots across occupied cells before filling the remaining budget by score. Record the grid and budget. Check for fewer holes in walls and distant desks at the same payload size.
3. **Encode.** Use 12 bytes for position and 12 for linear scales obtained by exponentiating `scale_0..2`. Use four bytes each for RGBA and quaternion. Compute color as `clamp(0.5 + 0.282095 × DC, 0, 1)`. This pipeline exports mapped opacity. Validate its range and quantize directly, avoiding the extra sigmoid used by converters that expect logits. Normalize and quantize the rotation in target `w,x,y,z` order.
4. **Check the result.** Use an anisotropic Gaussian of known orientation and translucent color patches to test rotation, color and alpha. Compare unpruned views at identical cameras. Reject empty files or lengths unequal to `count × 32`.

### 4.2 Opening at a captured viewpoint

The [pose predictor](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/anysplat.py) returns a camera-to-world matrix `C` and normalized intrinsics. The [upstream renderer](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/decoder/decoder_splatting_cuda.py) inverts the pose at render time. Keep Gaussian world coordinates unchanged. The server converts the [OpenCV camera axes](https://github.com/InternRobotics/AnySplat/blob/5f5e208a7dd57d52e43ea0d553a95eab526e8775/src/model/encoder/vggt/utils/pose_enc.py) into viewer parameters once.

- Search outward from the middle frame for a valid view with adequate coverage. Set `position = C[:3,3]`, `forward = C[:3,2]` and `up = -C[:3,1]`.
- Use median positive depth `d` among visible central Gaussians to set `target = position + d × forward` in relative scene units. Compute `fov_y_deg = degrees(2 × atan(0.5 / fy))` from the normalized focal length.
- Compare first, middle and last views in a 448 × 448 viewport for orientation and mirroring. Update aspect ratio on screen rotation. Reset restores the manifest camera. Allow bounding-box framing for debugging and flag missing valid poses as camera errors for submitted jobs.

### 4.3 Scene manifest

This is an illustrative response. Both profiles share a coordinate frame and initial camera. Validate the schema, profile and byte length before loading. Ask for a client update on unknown formats.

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

## 5. Job API and recovery

Prefix all relative routes with `/api/v1`. Each job belongs to the browser session that created it. Apply the same ownership check to downloads and serve only files listed in the manifest.

| Method and path | Request and response |
| --- | --- |
| `POST /jobs` | Send multipart field `video` and an `Idempotency-Key` header. After storing the input and queuing the job, return `202` and `{"job_id":"j_72ad","state":"queued"}` |
| `GET /jobs/{id}` | Return `job_id`, `state`, `updated_at` and `elapsed_ms`. Include `manifest_url` on success or `error.code` and `error.message` on failure |
| `GET /jobs/{id}/manifest.json` | Return the JSON in Section 4 when ready or `409` during processing |
| `GET /jobs/{id}/assets/{profile}.splat` | Stream the binary file with `Content-Length`. A download retry reuses the published result |

**Normal progression** follows `queued → extracting → reconstructing → packing → ready`. The browser tracks upload and local loading separately. Poll every two seconds in the foreground, back off on network errors and stop at `ready`, `failed` or `expired`. Show stages during inference without estimating a percentage.

| Condition | Recovery |
| --- | --- |
| Interrupted or duplicate submission | Generate a key per clip selection before uploading. Reuse the job for a retry from the same session with that key. Return `409` if its content differs. Give each new selection a fresh key |
| Invalid or oversized video | Enforce configurable size, duration and resolution limits. Check the codec and decoding. Return `413`, `415` or `422` with capture or conversion guidance |
| Insufficient frames, memory exhaustion or packaging failure | Enter `failed` with `INSUFFICIENT_FRAMES`, `GPU_OOM` or `PACK_FAILED`. Permit a separate 16-frame retry after a memory failure and record the changed setting |
| Worker restart or partial writes | Claim jobs in a SQLite transaction. On restart retain queued jobs, reconcile interrupted jobs with validated outputs and mark incomplete ones `WORKER_INTERRUPTED`. Validate files in a temporary directory on the same volume, rename it atomically and then mark the job `ready` |
| Denied or expired access | Return `404` across sessions. For an expired job return `410` with `expired` to its owner and offer resubmission |

## 6. Repository layout and deployment

This is the target structure. `web/`, `server/`, `pipeline/` and `data/` are proposed additions. Retain the existing command-line scripts to reproduce experiments separately.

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

- **Startup.** Replace the example values in [paths.example.env](../configs/paths.example.env) and export the variables explicitly. Check model code, weights and free storage. Start the worker, API and HTTPS gateway. Pin frontend dependencies and bundle static assets at build time.
- **Access and data.** Use a same-origin session cookie with `Secure`, `HttpOnly` and `SameSite` and validate the origin of writes. Generate directories on the server. Keep raw video, poses, logs and weights outside the static site. Configure queue and disk limits.
- **Retention.** For the demo, propose deleting videos, intermediates and models 24 hours after job completion or failure, skipping active downloads. Retain authorized evaluation samples separately. The phone holds the model for the current session by default. Explicit local saving is a later feature.
- **Observability.** Log stage timings, frame indices, source and published counts, bytes, peak GPU memory and failure reasons per job. Exclude video content and session credentials from logs. Keep large assets under the ignored `data/` tree.

## 7. Milestones and acceptance tests

**Start by opening a real model on a phone.** The original video, PLY and poses are absent from this checkout. The [RGB](../samples/classroom_rgb.mp4) and [depth](../samples/classroom_depth.mp4) clips are visual references. Retrieve matching PLY and pose files from one run. If unavailable, run Section 3 on the original clip or a new short recording.

| Milestone | Deliverable | Acceptance test |
| --- | --- | --- |
| M1 · Device viewer | Standalone converter, light asset, manifest and static viewer | Open a real scene on the target phone with the correct orientation. After disconnecting, all four camera actions work. Only `lite` is needed at this stage |
| M2 · Automated reconstruction | Job API, single-GPU worker and two profiles | Two clips finish in order in isolated directories. Repeated submissions reuse a job. Invalid inputs and worker restarts give explicit outcomes |
| M3 · Complete demo | Capture, upload, resume status, download and switch profiles | Go from a fresh recording to an interactive scene on one phone without copying files manually. A download interruption and retry reuse the reconstruction |
| M4 · Evaluation and delivery | Comparisons, device recording, English documentation and slides | Reproduce configurations and raw metrics. Show capture, reconstruction, interaction and recovery. Cover background, system design, algorithms, experiments and references in the [course presentation](https://cslinzhang.github.io/home/CV/CV.htm). Use English comments in submitted code |

### Evaluation protocol

| Question | Method | Measurements |
| --- | --- | --- |
| How long does the user wait? | Repeat cold and warm runs at least three times each with the same clip and network conditions. Time upload confirmation to first interaction on the phone and individual stages on the server | Median total time plus upload, queue, model loading, inference, export, packing, download and first-frame timings |
| Where is quality lost? | Fix the cameras, viewport and renderer. Compare the DC-only PLY with unpruned encoded data, then compare pruning methods at 250k and 500k splats | Payload bytes, retained fraction, PSNR, SSIM and crops of desk edges and windows. This measures compression fidelity. Assess reconstruction accuracy separately with held-out real views |
| How smooth is interaction? | Prioritize the Redmi K70 Pro. Record device, browser, render dimensions and thermal conditions. Move along the same 30-second path per profile. Exclude idle and background time | Interactive FPS, P95 frame time, first-frame latency, crash and context-loss counts. Mark memory unavailable if measurement is unreliable |
| What is the cost of fewer frames? | Sample 8, 16, 24 and 31 evenly spaced views over the same clip. Hold the packing budget fixed. [mem_test.py](../scripts/mem_test.py) uses the first N frames, so its records are a resource reference only | Inference time, peak GPU memory, Gaussian count and scene coverage |

Choose the default profile from device measurements. If 500k offers better detail and stable interaction, consider promoting it. If 250k is unstable, reduce render dimensions and the Gaussian budget before adding multi-resolution loading. Retain raw measurements and parameters to explain the choice.
