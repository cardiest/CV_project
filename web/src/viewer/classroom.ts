import type { CameraPose } from '@playcanvas/supersplat-viewer/settings'

// A clean checkout can capture and view new jobs without the ignored demo files.
const samples = import.meta.glob<string>('../../../outputs/mobile-viewer-preview/classroom-{250k,1m}.sog', {
  eager: true, query: '?url', import: 'default',
})
const lite = samples['../../../outputs/mobile-viewer-preview/classroom-250k.sog']
const quality = samples['../../../outputs/mobile-viewer-preview/classroom-1m.sog']

export interface Profile {
  id: 'lite' | 'quality'
  url: string
  count: number
  bytes: number
  sha256?: string
}

export interface Scene {
  name: string
  camera: CameraPose
  profiles: Profile[]
}

// Capture 16 (zero-based), transformed once to the frame used by both SOG files.
export const classroom: Scene = {
  name: 'Classroom',
  camera: {
    position: [-0.121593, -0.014914, -0.118126],
    target: [-1.29106, -0.407231, -0.780271],
    // A wider field of view keeps several rows of desks in portrait framing.
    fov: 70,
  },
  profiles: [
    { id: 'lite', url: lite, count: 250000, bytes: 3091391 },
    { id: 'quality', url: quality, count: 1000000, bytes: 11816262 },
  ],
}
