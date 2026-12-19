import type { CameraPose } from '@playcanvas/supersplat-viewer/settings'
import type { ViewerHandle } from '@playcanvas/supersplat-viewer/viewer'
import type { CameraComponent } from 'playcanvas'

export function readCamera(viewer: ViewerHandle, initial: CameraPose): CameraPose {
  const camera = viewer.app.root.findComponent('camera') as CameraComponent | null
  if (!camera) throw new Error('The scene has no active camera')
  const p = camera.entity.getPosition()
  const f = camera.entity.forward
  // The public handle has no orbit radius. A target on the current forward
  // ray preserves the framing, even after a pinch has moved the camera.
  const d = Math.hypot(...initial.position.map((v, i) => initial.target[i] - v))
  return {
    position: [p.x, p.y, p.z],
    target: [p.x + f.x * d, p.y + f.y * d, p.z + f.z * d],
    fov: camera.fov,
  }
}
