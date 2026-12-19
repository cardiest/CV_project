# Mobile 3DGS client architecture

[中文版本](MOBILE_ARCHITECTURE.zh-CN.md) · [System architecture and API](ARCHITECTURE.md) · [Reconstruction scripts](../README.md)

> **Design decision** | Serve the first release over HTTPS. Embed SuperSplat Viewer directly in a Vue component. The server runs AnySplat and SplatTransform. The phone handles capture, transfer and local rendering. An Android APK is optional.

> **Implemented** | The [viewer](../web/README.md) opens the two local classroom SOGs using the scene defined in `classroom.ts`. Capture, progress and fetching a manifest by job ID remain planned work.

The user records a clip, reviews it and confirms the upload. The page reports upload progress, followed by server processing stages. As soon as the light model is ready, the user can open the scene. Once the detailed model is available, switching profiles **at the same viewpoint** reveals changes in desk edges, walls and distant details.

## 1. Three screens for one reconstruction

| Route | What the user sees | Actions |
| --- | --- | --- |
| Capture `/` | Capture tips, camera and gallery actions, followed by a local preview with duration and size | Record, select, retake, upload or cancel transfer |
| Progress `/jobs/:id` | Queue → frame extraction → reconstruction → compression. Highlight the current step, elapsed time and any failure | Open the light scene as soon as available or return later |
| Viewer `/jobs/:id/view` | Full available canvas, light / high quality selector, reset and back. Show active Gaussian count and file size | Rotate with one finger, pan with two, pinch to zoom, compare and reset |

Keep camera and gallery actions on the first screen. Show a resume action when a job is pending. Preview and upload share this screen until the API returns `202`. Load the viewer route on demand. Update the canvas dimensions and safe-area insets on orientation changes and keep buttons outside the gesture region.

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

## 2. Stack and responsibilities

| Layer | Choice | Constraints |
| --- | --- | --- |
| App | Vue 3, TypeScript, Vite, Vue Router | Load capture immediately and [split the viewer route](https://vuejs.org/guide/best-practices/performance.html#code-splitting). Serve the SPA entry on route refresh |
| UI | Vant 4, CSS | Import only the buttons, progress bars, feedback and overlays in use. Preview with `<video controls playsinline>` |
| Network and state | Axios, Pinia | One same-origin client and one current-job store. Poll over HTTP |
| 3DGS | `@playcanvas/supersplat-viewer` + `playcanvas` | `SplatViewer.vue` owns one WebGL2 canvas and uses the viewer's camera controls. Load the engine and stylesheet only on the viewer route |
| Server | FastAPI, AnySplat, SplatTransform | Produce SOG v3 files at different Gaussian budgets from one reconstruction. Keep PLY, weights and compression tools off the phone |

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

- **Shared state** holds the job ID, stage, progress, manifest revision, available profiles and errors. Persist only the recovery ID in `sessionStorage`. On refresh query the server in the same session.
- **Page resources** stay with the modules that release them. Keep the video `File`, preview URL, compressed model `Blob`, request controllers and viewer handle in component or composable scope, outside deep reactive state.
- **First release** covers the current job and its result. Model libraries, persistent offline caches, resumable background transfers, PWA installation and APK packaging can follow later.

## 3. Camera capture and upload

### 3.1 Use the system camera

Connect two visible buttons to these inputs. The first requests the rear camera for recording. The second opens the file picker.

```html
<input type="file" accept="video/*" capture="environment">
<input type="file" accept="video/*">
```

[HTML Media Capture](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture) depends on the browser and operating system. If the browser opens a picker or camera access is denied, let the user record in the system camera and select the file. Preserve an existing valid selection when capture is cancelled.

- Encourage slow motion, overlapping views and a centered subject. Preview a selected file locally with `URL.createObjectURL(file)`. Revoke the URL on replacement, successful upload or exit.
- Start with MP4/H.264 as the validated baseline. The picker filter is a hint. Check for empty files and known limits in the client. The server decodes and verifies codec, orientation, duration and dimensions. For HEVC or MOV, explain conversion or recapture according to server capability.
- For an optional Android build, reuse the pages with Capacitor. The native adapter calls [Camera.recordVideo()](https://capacitorjs.com/docs/apis/camera#recordvideo) and converts its URI to an uploadable file. Test camera permissions, file access, WebView graphics and cross-origin session handling separately. Keep the browser path independent.

### 3.2 What upload progress means

1. After confirmation, use the Axios XHR adapter to send `POST /api/v1/jobs` with a `FormData` field named `video`. Let the browser set the multipart boundary. Generate an `Idempotency-Key` for each selection and reuse it for retries of that submission.
2. Display transferred request bytes and the percentage from `loaded / total` in [onUploadProgress](https://axios-http.com/docs/req_config). If the total is unknown, show bytes only. At 100%, indicate that the server still needs to acknowledge the request. Start job tracking after receiving the ID.
3. Prevent duplicate submissions and allow cancellation through `AbortController`. The server may already have accepted the request when the client aborts. Reuse the original key on retry. A refresh before receiving an ID requires file selection again. The first release does not resume partial byte transfers.

## 4. Server progress and early viewing

Share `useJobStatus` between the progress and viewer screens. Keep one poller per job. Call `GET /api/v1/jobs/{id}` two seconds after the previous request completes. Pause while hidden and query immediately on return or reconnection. Back off after network errors, retaining the last known status and a reconnect action.

| `state` | Display | Transition or action |
| --- | --- | --- |
| `queued` | Waiting, with queue position when `queue_position` is present | Keep the job ID |
| `extracting` | Extracting frames, with counts when the total is known | Use only reported values |
| `reconstructing` | Estimating poses and reconstructing, with elapsed time | Use indeterminate progress during the forward pass |
| `packing` | Compressing the light or high quality model, with the number of published profiles | Enable viewing as soon as `manifest_url` appears. Continue polling in the viewer |
| `ready` | Published profiles available | Stop polling after fetching the final manifest. Keep the light profile and a warning if the detailed model fails |
| `failed`, `expired` | Reason for failure or expiry | Stop polling and offer recovery based on the error |

**Example.** After 48 seconds one of two profiles is available. The user can open the light scene. The `1/2` count describes published profiles and gives no estimate of time remaining.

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

`progress` and `queue_position` are optional. `elapsed_ms` starts at server acceptance. Fetch the manifest when `manifest_revision` increases and discard stale responses. Accept a newer manifest if publication advanced during the request. Refreshing the choices must preserve the current view and leave the detailed file unloaded until requested. See [Sections 4–5 of the system design](ARCHITECTURE.md) for the full manifest and publication order.

## 5. SuperSplat Viewer as a Vue component

### 5.1 Component boundaries

- `ViewerView.vue` receives a scene and owns profile selection, feedback and reset. `ProfilePicker.vue` lists the available profiles with sizes and Gaussian counts. The job route will load the scene manifest once the API is available.
- `useProfile.ts` handles requests, progress, cancellation and rollback. On a cache miss it fetches the selected URL using Axios with `responseType: 'blob'` and checks `blob.size === profile.bytes`. The API manifest will provide the URLs.
- `SplatViewer.vue` creates an object URL in `show(profile, blob, camera)`, which resolves on the first frame. It exposes `snapshot()`, `freeze()` and `zoom()`, emits `lost` on graphics context loss and releases resources on unmount.

Import the [Viewer API](https://developer.playcanvas.com/user-manual/supersplat/developers/viewer-api/) and its CSS inside the lazy viewer route. This mounting excerpt assumes a mounted `container` with nonzero dimensions and `position`, `target` and `fov` from the manifest or a camera snapshot. Supply `contentFilename` because a Blob URL lacks an extension.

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

With `ui: false`, Vue supplies a small set of controls in place of the built-in toolbar. Enter `orbit` mode after the first frame. The handle returned by `createViewer()` signals initialization. Check `viewer.state.loaded` and subscribe to `loaded:changed` if necessary. Enable reset and commit the profile only after the first frame. Report download bytes, viewer `progress:changed` and first frame separately.

### 5.2 Compare profiles from the same viewpoint

| Choice | Initial target | Local classroom sample | Behavior |
| --- | ---: | ---: | --- |
| Light `lite` | 250,000 Gaussians | 3.09 MB | Download first to maximize compatibility |
| High quality `quality` | 1,000,000 Gaussians | 11.82 MB | Download on explicit selection. Show a pending label until ready |

Both profiles come from one reconstruction and share coordinates, camera and canvas resolution. Read real payload sizes from the manifest. The table gives one example.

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

1. Track `pending` and `active` separately. Keep the active scene interactive while displaying the requested profile and transfer progress. Reselecting the active profile cancels a pending switch. Each request owns an `AbortController`. Ignore results of cancelled requests.
2. After validating the download, lock the selector and snapshot the camera **at that moment**. Use `viewer.app` to read the main camera's position `p`, unit forward vector `f` and `fov`. Restore the direction with `target = p + d × f`. Prefer the current focus distance for `d` when available. Otherwise use the initial camera-to-target distance. The fallback preserves framing but may shift the pivot of subsequent orbits.
3. Show the last rendered frame while destroying the previous viewer, revoking its URL and mounting the next one. Keep one decoded scene and canvas. Cache successful compressed downloads in memory with a 16 MiB budget, enough for both classroom files. Retry a failed first load. For a failed switch, restore from the previous Blob and snapshot.
4. **Reset** remounts the current Blob at the initial scene pose without a network request. The built-in `resetCamera()` would return to the starting pose of this mount, which can be a snapshot taken at the last switch.
5. On exit, cancel polling and transfers, detach listeners, call `destroy()`, revoke object URLs and drop references. Immediately destroy a stale handle if asynchronous initialization finishes after the page closes.

## 6. Failure handling and acceptance

| Condition | Expected response |
| --- | --- |
| Failed upload or rejected input | Keep the preview. Allow network retries. For `413 / 415 / 422` suggest reducing size, changing codec or recording again respectively |
| Refresh or disconnection | Recover job status by ID. Keep an open scene interactive. Explain that an uncached profile needs a connection. Distinguish unavailable access from expiry on `404 / 410` |
| Detailed profile fails to build, transfer stops or file is incomplete | Retain the light profile. Retry recoverable requests only. Keep reconstruction and compression on the server |
| WebGL2 unavailable, first frame times out or graphics context is lost | Explain the issue, stop waiting, release broken instances and offer a light-profile retry. Label any resolution reduction so it does not confound compression comparisons |

**Evidence so far.** The local 31-view classroom experiment used SuperSplat Viewer 1.44.0, PlayCanvas 2.25.0 and SplatTransform 3.13.1. The local samples in `outputs/mobile-viewer-preview/` are excluded from Git. Run `npm test` in `web/` to reproduce the [viewer tests](../web/tests/viewer.spec.ts).

**Implementation and acceptance order**

- [x] **Viewer.** Desktop Chrome touch emulation preserved position, direction and field of view over ten switches after orbit and pinch. Both profiles downloaded once. Switching, interaction and reset worked offline. Tests also cover cancellation, corrupt data, context loss and narrow screens in both orientations.
- [ ] **Phone validation.** Check gestures, memory, graphics resource cleanup and thermal behavior over repeated switches on a handset.
- [ ] **Capture and progress.** Test recording, cancellation, selection, retakes, upload and retry on Android Chrome. Verify that the first route requests no PlayCanvas, viewer code or SOG assets. Distinguish upload completion from server acceptance.
- [ ] **Integration.** Record and open a scene on one phone. Open the light model while high quality is pending. Verify refresh, background recovery, interrupted switching and expiry. Network traces should show one reconstruction, no prefetch of the detailed model and no upload on switching.
- [ ] **Performance.** Start with the Redmi K70 Pro. Record browser, canvas dimensions, first-frame and switching delays, interactive FPS and P95 frame time on the same 30-second path. Tune the budgets using phone results and retain raw data for both profiles.
