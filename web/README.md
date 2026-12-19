# SplatCam · Mobile 3DGS

Open `/` to record or choose a video. Review it locally and confirm the upload.
The page reports real XHR bytes and waits for the server to accept the file.
The job page at `/jobs/:id` polls for progress and offers Lite as soon as
it is published. The viewer at `/jobs/:id/view` observes new profiles without
interrupting navigation. The home page defers the engine and scene downloads.

## Run locally

Use Node.js 20.19+ on the 20.x line or 22.12+ and npm. For uploads start
the [local GPU service](../server/README.md) in a separate terminal.
The development server and preview proxy `/api` to `http://127.0.0.1:8016`.
Set `JOBS_API` before starting Vite to use another upstream with this API.

For the optional classroom demo and full viewer test suite place these
existing samples in `outputs/mobile-viewer-preview/` at the repository root.
The demo opens at `/jobs/classroom/view` and works without the API.

| Profile | File | Gaussians | Bytes |
| --- | --- | ---: | ---: |
| Lite | `classroom-250k.sog` | 250,000 | 3,091,391 |
| High | `classroom-1m.sog` | 1,000,000 | 11,816,262 |

From the repository root run

```sh
cd web
npm ci
npm run dev
```

Open the local URL printed by Vite. The two file imports in
[the scene definition](src/viewer/classroom.ts) become hashed URLs during
the production build. The source video, PLY and weights stay outside `dist/`.

## Open on a phone

After installing the [server dependencies](../server/README.md), run these
commands from the repository root on a trusted network. Devices that can
reach the computer will also be able to submit jobs to the GPU service.
Wait for jobs to finish before replacing an existing API or Vite preview.

```powershell
npm run build --prefix web
./envs/anysplat/Scripts/python.exe -m server.preview --host 0.0.0.0
```

Use port 4173 on the address of the network the phone actually joined.
For a Windows mobile hotspot, check its virtual adapter with `ipconfig`
and open its address, typically `http://192.168.137.1:4173/`. The page
and API share one listener and GPU queue. The same process also listens
on 127.0.0.1:8016 for development. Stop with Ctrl+C when finished.
Switching host addresses creates a separate library and browser session.

- **Record video** requests the system camera with the rear camera preferred.
  Browser behavior varies. Use **Choose local video** for existing recordings.
  MP4 and MOV clips may use H.264 or HEVC. Keep them within 1–60 seconds,
  4K and 200 MiB. For deployment use HTTPS and route `/api` to FastAPI.
- Keep the page open while uploading. After eight seconds without progress
  the page shows the upload ID. After 60 seconds without progress or
  confirmation it stops waiting and keeps the clip for manual retry.
  Retry sends the same clip again with
  the original submission key. After acceptance, the task ID in session
  storage lets the same tab resume polling after a refresh. Polls pause
  while hidden. A single brief error gets a silent retry after 700 ms.
  Further retries back off to 30 seconds. Match IDs in **Connection log**
  with the API's `data/jobs/access.log` to investigate a failed poll.
- Open **Library** at `/library` to see current and previous jobs. It keeps
  metadata in local storage for this origin and merges jobs from the same
  browser session. Use the original browser, hostname and port. Clearing
  site data removes local records, saved models and the session cookie.
  When a new job finishes, the library or job page saves every available
  SOG and the manifest together in IndexedDB. On HTTPS, a verified readback
  releases the server files. Open an older job to copy it locally as well.
  Browser storage can be evicted. Keep the original footage.
- In **Fly**, drag one finger to look around, drag two to pan and pinch to
  move past the original focus. Tap the mode button to switch to **Orbit**
  for object inspection. On desktop use left drag, right drag and the wheel.
- Switch between **Lite** and **High** to compare the same view. The numbers
  on each button show the Gaussian count and the file size in decimal MB.
  You can keep moving while the other file downloads. Tap the current
  profile to cancel a pending transfer.
- The circular arrow resets the camera on the selected profile. The demo
  uses capture 16 (zero-based) with a 70° field of view for portrait screens.
- A production build on HTTPS caches the app shell and viewer for offline
  reopening once a model is saved. The built-in demo uses just the page's
  16 MiB memory cache. Only one scene is decoded at a time.

## Verification

```sh
npm run check
npm test
```

The [mobile tests](tests/mobile.spec.ts) exercise file inputs, local preview,
throttled multipart upload, cancellation, retry, job recovery, history when
the API is unreachable, transient polling errors and early Lite.
The [viewer tests](tests/viewer.spec.ts) share a separate Vite process on
loopback port 5182 with a test API on port 5183. Set `CHROME_CHANNEL`
to another installed Chromium channel if needed. Tests exercise real SOG
decoding, touch, camera position, forward direction and field of view across
ten switches, offline reset, delayed and failed requests, corrupt input,
WebGL context loss and narrow portrait and landscape layouts.

The viewer exposes camera position and direction but no public orbit radius.
[Camera restoration](src/viewer/camera.ts) uses the authored focus distance
along the current forward ray. Framing is preserved. The next orbit can
have a different pivot after zooming or refocusing.

Desktop touch emulation does not measure phone GPU memory, heat or sustained
frame rate. See the [mobile plan](../docs/MOBILE_ARCHITECTURE.md) for the
remaining device checks. Chrome is the default browser.
