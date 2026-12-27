# Local reconstruction service

The [mobile client](../web/README.md) proxies requests to this service. Use
one Uvicorn process. A bounded [pipeline](pipeline.py) shares a single
[resident AnySplat process](inference.py) across jobs. SQLite stores job
ownership, status and published scene metadata.

## Scheduling

The public and preview entry points start loading the model in the background
at startup. The API-only entry point starts it on first use. The subprocess
keeps the model in evaluation mode, drops per-job tensors and releases unused
CUDA cache after each request. A timeout, worker crash or CUDA exception
discards the process. The next GPU request starts a fresh process. Shutdown
drains accepted work before closing the model.

Up to three jobs can be active. Two may extract frames simultaneously.
Inference and packing each follow submission order, even if a later clip
finishes extraction first. CUDA inference, CUDA pruning and WebGPU merges
share one exclusive GPU slot. The CPU can export another job or encode SOG
while this slot is occupied. Packing still publishes Lite before Quality.
The API keeps its existing states. After frame selection, a job stays in
`extracting` until its inference turn. The `packing` state includes CPU
export and waiting for the packer. Only jobs awaiting admission to extraction
have a queue position.

The worker stages float32 attributes, camera poses and selected JPEGs in
each job's private workspace. The [CPU exporter](prepare.py) writes the
canonical PLY directly, retaining the reference rotation conversion and
opacity transform. It skips unused higher-order SH coefficients. The
offline `scripts/run_infer.py` and `server/prepare.py` commands still support
the original two-step export. The private log includes stage start and end
times in Unix seconds on `[timing]` lines.

## Start

Use the repository's working AnySplat Python environment with both weight
directories, the patched AnySplat checkout, CUDA and Node.js on PATH.
The Python executable running Uvicorn also runs inference. On this Windows
checkout the source is under `tools/AnySplat`. Otherwise the existing
`ANYSPLAT_DIR` or `AnySplat` at the repository root is used.
Large scenes need a WebGPU adapter for adaptive decimation. Encoding uses
the CPU. Run these commands from the repository root.

```powershell
npm ci --prefix server
./envs/anysplat/Scripts/python.exe -m pip install -r server/requirements.txt
npm ci --prefix web
npm run build --prefix web
./envs/anysplat/Scripts/python.exe -m server.preview --host 0.0.0.0
```

On Linux use `envs/anysplat/bin/python` for both Python commands. To check
available adapters use `node server/node_modules/@playcanvas/splat-transform/bin/cli.mjs --list-gpus`.
On trusted networks `server.preview` serves the built site and API directly
on port 4173, with no intermediate TCP connection on each request. It also
binds 127.0.0.1:8016 for Vite development. Use `--api-port 0` to disable
the extra listener. Run only one process against a given jobs directory.
For API-only development start `python -m uvicorn server.app:app --host
127.0.0.1 --port 8016 --timeout-keep-alive 25` and run Vite separately.
For [public deployment](../docs/PUBLIC_DEPLOYMENT.zh-CN.md), use
`./deploy/Start-Public.ps1` from the project root on the GPU host.
It starts frpc and Caddy for automatic HTTPS and serves the public build
on loopback port 8417 with separate job storage. Public mode disables the
development listener and diagnostics. Use `-Stop` to drain and shut down.

## Behavior and limits

- `GET /api/v1/session` establishes an HttpOnly session cookie before POST.
  The cookie is Secure over HTTPS. A repeated upload under the same session
  and idempotency key reuses the original job if the bytes match.
- `GET /api/v1/jobs` lists the current session's jobs, newest first.
  Calling this endpoint with an existing cookie or establishing a session
  sets a 90-day cookie lifetime. This does not set an expiry on job files.
- During development Vite reuses upstream connections. The rotating
  `data/jobs/access.log` records the server time, route, job ID, poll ID,
  response code and milliseconds until response headers. Match the poll ID
  to the client's connection log. Status and manifest share an ID in a poll.
  An absent entry may indicate a failure before reaching the API. A 200
  response does not guarantee the client received every byte.
- To diagnose a slow upload, look up the 16-character ID from the phone
  in the same log. Each attempt has a unique ID, separate from the secret
  used to deduplicate retries. The server records arrival, first bytes,
  five-second progress, idle time, body completion or disconnect, copy and
  validation times and the final outcome. The body count includes multipart
  headers. Neither the filename, video contents, session cookie nor retry key
  appears in the log. A stall before body completion and a long validation
  require different investigations. A 75-second wait for the next body chunk
  ends the upload with HTTP 408 and closes the connection. The entire body
  has a 15-minute deadline. The log rotates at 2 MB with two backups.
- `POST /api/v1/jobs` expects a multipart `video` and `Idempotency-Key`.
  MP4/MOV, H.264 or HEVC, 1–60 seconds, up to 4096 × 2160 pixels and
  200 MiB. The API checks the stream with FFmpeg, saves the uploaded file
  and sends 202 after queueing. Up to four jobs can wait. Before parsing
  a request, allow two concurrent uploads and twelve attempts per minute
  globally. Require 5 GiB plus twice the request size free on the jobs volume.
- `GET /api/v1/jobs/{id}` returns state and elapsed time. The worker selects
  up to 80 inputs during `extracting`. Compression runs in order
  from one reconstruction, first 250k then 1M. Only validated SOGs become
  accessible. The status links to the current manifest. A failed second pass
  preserves Lite. See [the contract](../docs/ARCHITECTURE.md).
- The server keeps each accepted video at `<JOBS_DIR>/<job_id>/input.mp4`
  until manually removed, even if reconstruction fails or the job record
  expires. The default root is `data/jobs/` locally and `data/public-jobs/`
  for the public service. The API only serves published SOGs. Monitor
  disk space and restrict access to the job directories.
- Processing clears temporary workspaces. Failed jobs also discard partial
  models. Ready jobs with `archive: "release"` accept
  `POST /api/v1/jobs/{id}/stored` from the same session with the manifest
  `revision` and a `sha256` map keyed by profile ID. A matching receipt
  removes the published models and hides the job from server history.
  Cleanup runs on startup and every five minutes. It retries failed
  deletions and removes unclaimed models and deduplication records 24 hours
  after completion. Legacy jobs keep their files and use `archive: "retain"`.
- On startup queued jobs resume. Interrupted jobs with a published Lite
  keep that result. Other interrupted work reports a failure. Stop the
  process before maintaining its data directory.

## Adaptive keyframe selection

The [worker](pipeline.py) uses the [same selector](../scripts/frame_selection.py)
as the [quality study](../results/quality-vs-2fps.md). K5b estimates the input
count from optical flow. F selects the sequence by dynamic programming over
sharpness, exposure, track retention, spatial coverage and time/motion spacing.

1. Decode the full clip at 6 fps into 320 × 320 grayscale center crops. The
   60-second upload limit bounds this pass to 360 candidates.
2. Keep at least one input per sliding window of three candidates when feasible.
   If tracking is weak on most adjacent pairs, sample evenly at the minimum
   density (`weak_tracking`). If the minimum would exceed the budget, use the
   full budget uniformly across the clip including both ends (`density_infeasible`).
   This happens above 240 candidates with the default budget.
3. Decode the selected indices on the same 6 fps grid at source resolution.
   AnySplat consumes the ordered JPEGs in one pass. The private `worker.log`
   records the policy, grid rate, candidate count, cap, chosen zero-based grid
   indices, actual input count and fallback reason on the `[selection]` line.

`JOB_FRAMES` optionally lowers the input cap for smaller GPUs. The default and
hard maximum are both 80. Values below 2 are raised to 2. Remove any legacy
`JOB_FRAMES=31` override before starting the service to use the new default.

## Adaptive Gaussian pruning

The worker uses [adaptive pruning](../scripts/adaptive_pruning.py) by default
in the existing `packing` phase for reconstructions above the Quality budget.
It computes the viewer camera from the full reconstruction first. The pruner
runs in the resident process and releases its temporary CUDA buffers before
SplatTransform starts. It reads `canonical.ply`, `classroom_poses.pt` and
the ordered JPEGs consumed by AnySplat, starting at `frames/00001.jpg`. It checks the
numbering and pose count. No offline split or test images are required.

Up to eight views provide image gradients and projected footprints. Each
occupied 4×4 tile retains a representative. The sampler estimates the count
from opacity, projected radius and edge strength and can round up near a full
merge boundary. It allocates the count by projected area with seed 42 and
corrects tile opacity after sampling. The usual ceiling is 4,194,304 rows.
Opacity and coverage floors take precedence. See the [study](../results/adaptive-pruning.md)
for the rule, measurements and image quality tradeoffs.

To replay a captured scratch directory, run
`python scripts/adaptive_pruning.py <scratch> --minimum 1000000` from the
repository root. Use a private copy containing the same PLY, poses and JPEGs.
The command writes `pruned.ply` and `pruning.json` in that copy. The worker
and the offline runner share the same sampling implementation. Gradient
magnitudes use an explicit square root and tile sums use fixed-point
accumulation to avoid changes from buffer alignment and CUDA summation order.

The private `[packing]` entry for `prune` logs the raw count, demand, kept
count, protected tiles, edge counts and opacity errors. The worker verifies the
row count and finite logit opacity in `pruned.ply`. A failed pruning call or
invalid intermediate falls back to the original shared route. Inputs already
within the Quality budget skip pruning. All intermediate files remain in the
job's temporary workspace.

## Shared Gaussian packing

The [packer](../scripts/gaussian_packing.py) computes the shared count from
the actual rows entering the merge. It reuses complete adaptive merge generations
down to the last count that still covers Quality. For example, pruning a
5,869,650-row scene to 4,000,000 permits two full rounds to 1,000,000.
Lite and Quality then branch from that unquantized
intermediate. Its `opacity_linear` can exceed one and must survive unchanged.
The worker publishes Lite as soon as it passes validation. It never builds
Quality from a quantized Lite file.

If a full halving would go below 1M, both tiers use the merge input directly.
If the intermediate is exactly 1M, Quality only needs encoding. Models of at
most 250k Gaussians yield a single asset. The scratch directory retains the
original until packing finishes. A shared-stage failure switches to independent
packing. A failed branch using the intermediate retries from the original once.
If Quality still fails, the existing Lite and `QUALITY_FAILED` behavior remain.

The `[packing]` records in `worker.log` give cumulative seconds from the
canonical input through each stage, including subprocess startup. The Lite
and Quality entries include archive validation and precede their respective
digest calculations and publication. Fallback records identify the failed step.
The [original comparison](../results/packing-pilot.md) uses CLI timers.

## Compare phone and server throughput

With `server.preview` running, open `/network.html` on the phone and tap
the test button. This measures three short requests, a 512 KiB download
and two uploads of the same random 512 KiB block, once raw and once inside
a multipart form. No clip, job, model or GPU is involved. The screen
reports end-to-end times including the request round trip. The server
records body receipt times and the browser's ping and download times in
`data/jobs/access.log` under `link_test`. The test limits each upload to
15 seconds. A short transfer cannot establish sustained throughput.

Compare the same phone on the PC hotspot and a separate LAN. Slow results
for both uploads point to a shared transport or client problem. If both
are fast but a longer video stalls, check sustained throughput, file
access and phone backgrounding. Use the IP for the selected adapter.

## Check the API

With `httpx` installed in the same environment, run
`python -m unittest discover -s server -t .`
from the repository root. The extraction tests use synthetic videos and real
FFmpeg to check frame placement, both fallbacks and the 80-view cap. The API test uses
a temporary database, the sample clip and a stub queue. It checks input
validation, duplicate submission, manifest publication, partial failure
and access across sessions without starting an inference job.

## Measure the queue

See the [two-round service measurements](../results/queue-benchmark.zh-CN.md)
and [timings and image quality data](../results/queue-benchmark.json).

Use the same video files in the same order for each revision. Run with
`httpx` installed, a new output directory per run and an otherwise idle GPU.
The [runner](../scripts/benchmark_queue.py) uses real multipart requests
through FastAPI TestClient, a private job database and the full GPU worker.
It includes the first model load in the cold request. The second single
request and the burst reuse the running service. The burst starts at the
first POST and ends when all jobs report ready. Polling adds about 150 ms
of resolution. WAN transfer and phone rendering are outside this test.

```powershell
python -m scripts.benchmark_queue outputs/after --keep --single b.mp4 a.mp4 b.mp4 c.mp4 d.mp4
python scripts/compare_queue.py outputs/before outputs/after
```

`--keep` retains private PLYs and poses in addition to the videos, logs and
models. Allow several GiB per run. The comparison uses views between the
first and last selected frames that were excluded from inference. It expects
the default 250k and 1M profiles and the local gsplat renderer.
