# Classroom 3DGS viewer

Vue 3 and TypeScript embed SuperSplat Viewer directly in the page. This first
screen uses a static classroom scene and renders both SOG files with WebGL2.
It runs independently of the reconstruction and upload services.

## Run locally

Use Node.js 20.19+ on the 20.x line or 22.12+ and npm. Place the two existing
classroom files in `outputs/mobile-viewer-preview/` at the repository root.
They are local reconstruction outputs, excluded from Git. The page, build
and browser tests require these exact samples.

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

Open the local URL printed by Vite. The demo serves the classroom at the root.
There is no job lookup yet. The two file imports in
[the scene definition](src/viewer/classroom.ts) become hashed URLs during
the production build. The source video, PLY and weights stay outside `dist/`.

## Open on a phone

From `web/` run the following on a trusted network. This serves the built
viewer and both models to devices that can reach the computer.

```sh
npm run build
npm run preview -- --host 0.0.0.0
```

Connect the phone to the same Wi-Fi and open the **Network** URL printed
by Vite. Use the computer's LAN address on the phone. Stop the preview
with Ctrl+C when finished.

- Drag one finger to orbit, drag two to pan, pinch to zoom and tap to focus.
  On desktop use left drag, right drag, the wheel and click.
- Switch between **Lite** and **High** to compare the same view. The numbers
  on each button show the Gaussian count and the file size in decimal MB.
  You can keep moving while the other file downloads. Tap the current
  profile to cancel a pending transfer.
- The arrow resets the camera on the selected profile. The initial view
  uses capture 16 (zero-based) with a 70° field of view for portrait screens.
- Once both files have opened, disconnect the network and try another
  switch and reset. Keep the tab open. The 16 MiB in-memory cache lasts for
  this page session. Only one scene is decoded at a time.

## Verification

```sh
npm run check
npm test
```

The [Playwright suite](tests/viewer.spec.ts) starts its own Vite process on
loopback port 5182 and uses installed Chrome by default. Set `CHROME_CHANNEL`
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
remaining device checks and service integration.
