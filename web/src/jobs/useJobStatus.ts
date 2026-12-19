import axios from 'axios'
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { httpStatus, readScene, readStatus } from '../api/jobs'
import { useJob } from '../stores/job'
import { useLibrary } from '../stores/library'
import { archive, savedModel } from '../stores/models'
import { tr } from '../ui'

function describe(error: unknown) {
  const status = httpStatus(error)
  if (status) return 'HTTP ' + status
  if (!navigator.onLine) return tr('设备离线', 'Device offline')
  if (!axios.isAxiosError(error)) return tr('响应格式异常', 'Unexpected response')
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error.code ?? '')) return tr('请求超时', 'Timed out')
  return tr('未收到响应', 'No response')
}

export function useJobStatus() {
  const job = useJob()
  const library = useLibrary()
  const route = useRoute()
  const connection = ref<'online' | 'retry' | 'missing'>('online')
  const message = ref('')
  const incidents = ref<string[]>([])
  let request: AbortController | undefined
  let timer: number | undefined
  let failures = 0
  let finished = false

  function pause() {
    window.clearTimeout(timer)
    request?.abort()
    request = undefined
  }
  async function refresh() {
    pause()
    if (document.hidden || finished) return
    const id = job.id
    const { signal } = request = new AbortController()
    const trace = Array.from(crypto.getRandomValues(new Uint8Array(8)), n => n.toString(16).padStart(2, '0')).join('')
    let manifest = false
    let started = performance.now()
    try {
      const saved = await savedModel(id)
      if (signal.aborted) return
      if (saved) {
        job.status = saved.status
        job.scene = { ...saved.scene, name: tr('我的场景', 'My scene') }
        library.update(saved.status)
        finished = true
        connection.value = 'online'
        return
      }
      const status = await readStatus(id, signal, trace)
      if (signal.aborted) return
      job.status = status
      library.update(status)
      if (status.state === 'expired' || status.state === 'failed') {
        job.scene = undefined
        finished = true
      } else {
        manifest = true
        started = performance.now()
        if (status.manifest_url && (job.scene?.revision ?? 0) < (status.manifest_revision ?? 1)) {
          const next = await readScene(status, signal, tr('我的场景', 'My scene'), trace)
          if (signal.aborted) return
          job.scene = next
        }
        if (status.state === 'ready') {
          const scene = job.scene
          if (!scene) throw new Error('Final manifest unavailable')
          void archive(status, async () => scene)
          finished = true
        }
      }
      connection.value = 'online'
      failures = 0
    } catch (e) {
      if (signal.aborted) return
      if (!manifest && [404, 410].includes(httpStatus(e) ?? 0)) {
        // Another tab may have committed the model during this request.
        if (await savedModel(id) || signal.aborted) return
        finished = true
        connection.value = 'missing'
        library.unavailable(id)
        job.forget()
      } else {
        const kind = manifest ? tr('模型清单', 'Manifest') : tr('任务进度', 'Job status')
        message.value = kind + ' · ' + describe(e)
        const ms = Math.round(performance.now() - started)
        const line = [new Date().toLocaleTimeString(), message.value, ms + ' ms', trace].join(' · ')
        incidents.value = [line, ...incidents.value].slice(0, 8)
        failures++
        // A dropped connection does not imply that processing has stopped.
        // Retry a single transient failure before interrupting the user.
        if (failures >= 2 || !navigator.onLine || ms >= 10000) connection.value = 'retry'
      }
    } finally {
      if (!signal.aborted && !finished) {
        const delay = failures === 1 ? 700 : Math.min(30000, 2000 * 2 ** Math.max(0, failures - 2))
        timer = window.setTimeout(refresh, delay)
      }
    }
  }
  watch(() => route.params.id, id => {
    if (typeof id !== 'string') return
    job.open(id)
    failures = 0
    finished = false
    incidents.value = []
    connection.value = 'online'
    void refresh()
  }, { immediate: true })
  document.addEventListener('visibilitychange', refresh)
  window.addEventListener('online', refresh)
  onBeforeUnmount(() => {
    pause()
    document.removeEventListener('visibilitychange', refresh)
    window.removeEventListener('online', refresh)
  })
  return { job, connection, refresh, incidents, message }
}
