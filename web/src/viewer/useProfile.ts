import axios from 'axios'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import type SplatViewer from './SplatViewer.vue'
import type { Profile, Scene } from './classroom'

type Phase = 'download' | 'render' | 'restore' | 'reset' | 'ready' | 'failed'

export function useProfile(scene: Scene) {
  const viewer = shallowRef<InstanceType<typeof SplatViewer>>()
  const active = shallowRef<Profile>()
  const pending = shallowRef<Profile>()
  const phase = ref<Phase>('download')
  const error = ref<'download' | 'render' | 'lost' | null>(null)
  const progress = ref(0)
  const locked = computed(() => ['render', 'restore', 'reset'].includes(phase.value))
  const canMove = computed(() => !!active.value && !locked.value && phase.value !== 'failed')
  let controller: AbortController | undefined
  let retryTarget = scene.profiles[0]

  // Cache only compressed files explicitly selected by the user. Both classroom
  // profiles fit in 16 MiB. The GPU always has a single decoded scene.
  const cache = new Map<string, Blob>()
  function remember(profile: Profile, data: Blob) {
    const bytes = Array.from(cache.values()).reduce((n, blob) => n + blob.size, 0)
    if (!cache.has(profile.url) && bytes + data.size > 16 * 1024 * 1024) cache.clear()
    cache.set(profile.url, data)
  }

  function cancel() {
    controller?.abort()
    controller = undefined
    pending.value = undefined
    if (active.value) phase.value = 'ready'
  }

  async function select(profile: Profile, reset = false) {
    const stage = viewer.value
    if (locked.value || !stage) return
    const previous = active.value
    cancel()
    error.value = null
    if (!reset && previous?.id === profile.id) return

    retryTarget = profile
    const request = new AbortController()
    controller = request
    pending.value = profile
    progress.value = 0
    phase.value = 'download'
    let camera = scene.camera
    let replacing = false
    try {
      let data = cache.get(profile.url)
      if (!data) {
        const response = await axios.get<Blob>(profile.url, {
          responseType: 'blob',
          timeout: 90000,
          signal: request.signal,
          onDownloadProgress({ loaded }) {
            if (!request.signal.aborted) progress.value = Math.min(100, Math.floor(loaded * 100 / profile.bytes))
          },
        })
        data = response.data
        if (data.size !== profile.bytes) throw new Error('Incomplete SOG file')
      }
      if (request.signal.aborted) return
      phase.value = reset ? 'reset' : 'render'
      if (previous) {
        await stage.freeze()
        if (request.signal.aborted) return
        // Read at handoff since the user can still move during transfer.
        if (!reset) camera = stage.snapshot() ?? scene.camera
      }
      replacing = true
      await stage.show(profile, data, camera)
      if (request.signal.aborted) return
      remember(profile, data)
      active.value = profile
      phase.value = 'ready'
    } catch (reason) {
      if (request.signal.aborted) return
      console.error('Failed to display profile', profile.id, reason)
      error.value = replacing ? 'render' : 'download'
      const fallback = previous && cache.get(previous.url)
      if (previous && replacing && fallback) {
        phase.value = 'restore'
        try {
          await stage.show(previous, fallback, camera)
        } catch {
          active.value = undefined
        }
      }
      phase.value = active.value ? 'ready' : 'failed'
    } finally {
      if (controller === request) {
        controller = undefined
        pending.value = undefined
      }
    }
  }

  function lost() {
    cancel()
    active.value = undefined
    retryTarget = scene.profiles[0]
    phase.value = 'failed'
    error.value = 'lost'
  }

  onMounted(() => select(scene.profiles[0]))
  onBeforeUnmount(() => {
    cancel()
    cache.clear()
  })

  return {
    viewer, active, pending, phase, error, progress, canMove, select, lost, cancel,
    retry: () => select(retryTarget),
    reset: () => active.value && select(active.value, true),
  }
}
