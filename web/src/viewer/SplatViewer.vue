<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import type { ViewerHandle } from '@playcanvas/supersplat-viewer/viewer'
import { defaultSettings, type CameraPose } from '@playcanvas/supersplat-viewer/settings'
import '@playcanvas/supersplat-viewer/viewer.css'
import { readCamera } from './camera'
import type { Profile } from './classroom'

const props = defineProps<{ initial: CameraPose }>()
const mode = defineModel<'fly' | 'orbit'>('mode', { required: true })
const emit = defineEmits<{ lost: [] }>()
// Fetch the engine alongside the first SOG, after mounting the page controls.
const engine = import('@playcanvas/supersplat-viewer/viewer')
const container = ref<HTMLDivElement>()
const cover = ref('')
let viewer: ViewerHandle | undefined
let objectUrl = ''
let disposed = false
let cancelWait: (() => void) | undefined

watch(mode, value => {
  if (viewer?.state.loaded && viewer.state.cameraMode !== value) viewer.state.cameraMode = value
})

function snapshot() {
  return viewer?.state.loaded ? readCamera(viewer, props.initial) : undefined
}

function release() {
  cancelWait?.()
  const old = viewer
  viewer = undefined
  old?.destroy()
  // createViewer can reject after inserting its root, before returning a handle.
  container.value?.replaceChildren()
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  objectUrl = ''
}

function firstFrame(handle: ViewerHandle) {
  return new Promise<void>((resolve, reject) => {
    const done = (error?: Error) => {
      window.clearTimeout(timer)
      handle.events.off('loaded:changed', ready)
      handle.app.assets.off('error', failed)
      cancelWait = undefined
      if (error) reject(error)
      else resolve()
    }
    const ready = () => done()
    const failed = () => done(new Error('Scene decoding failed'))
    const timer = window.setTimeout(() => done(new Error('First frame timed out')), 30000)
    cancelWait = failed
    handle.app.assets.once('error', failed)
    if (handle.state.loaded) ready()
    else handle.events.once('loaded:changed', ready)
  })
}

// Keep the last rendered image across teardown without two WebGL contexts.
async function freeze() {
  const old = viewer
  if (!old?.state.loaded) return
  old.state.inputEnabled = false
  await new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, 300)
    old.app.once('frameend', () => {
      window.clearTimeout(timer)
      if (viewer === old) {
        const canvas = container.value?.querySelector('canvas')
        if (canvas) {
          try {
            cover.value = canvas.toDataURL('image/jpeg', 0.9)
          } catch {
            // An unavailable preview should not prevent a profile change.
            cover.value = ''
          }
        }
      }
      resolve()
    })
    old.app.renderNextFrame = true
  })
}

async function show(profile: Profile, data: Blob, camera: CameraPose) {
  const { createViewer } = await engine
  release()
  if (disposed || !container.value) throw new Error('Viewer unmounted')
  const settings = defaultSettings()
  settings.cameras[0].initial = camera
  settings.background.color = [0.075, 0.08, 0.075]
  objectUrl = URL.createObjectURL(data)
  try {
    const handle = await createViewer({
      container: container.value,
      settings,
      contentUrl: objectUrl,
      contentFilename: profile.id + '.sog',
      renderer: 'webgl',
      noanim: true,
      ui: false,
    })
    if (disposed) {
      handle.destroy()
      throw new Error('Viewer unmounted')
    }
    viewer = handle
    // Use the same render resolution for both models, including touch devices.
    handle.state.quality = 'default'
    container.value.querySelector('canvas')?.addEventListener('webglcontextlost', () => {
      if (viewer !== handle) return
      if (cancelWait) cancelWait()
      else {
        release()
        emit('lost')
      }
    }, { once: true })
    await firstFrame(handle)
    // In fly mode pinch translates along the view direction. It can pass
    // the original orbit target without shrinking the two-finger pan scale.
    handle.state.gamingControls = false
    handle.state.cameraMode = mode.value
    handle.events.on('cameraMode:changed', (value: string) => {
      if (viewer === handle && (value === 'fly' || value === 'orbit')) mode.value = value
    })
    cover.value = ''
  } catch (error) {
    release()
    throw error
  }
}

function zoom(deltaY: number) {
  const canvas = container.value?.querySelector('canvas')
  if (!viewer?.state.loaded || !canvas) return
  const rect = canvas.getBoundingClientRect()
  canvas.dispatchEvent(new WheelEvent('wheel', {
    bubbles: true, cancelable: true, deltaY,
    clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2,
  }))
}

defineExpose({ show, snapshot, freeze, zoom })
onBeforeUnmount(() => {
  disposed = true
  release()
})
</script>

<template>
  <div class="stage">
    <div ref="container" class="surface"></div>
    <img v-if="cover" class="still" :src="cover" alt="" />
  </div>
</template>
