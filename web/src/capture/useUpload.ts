import { computed, onBeforeUnmount, ref } from 'vue'
import { upload, httpStatus } from '../api/jobs'
import { tr } from '../ui'

// Keep the upload identifier independent of the key used to deduplicate retries.
function randomId(length: number) {
  return Array.from(crypto.getRandomValues(new Uint8Array(length)), n => n.toString(16).padStart(2, '0')).join('')
}

function failure(status?: number) {
  switch (status) {
    case 413: return tr('视频过大，请将文件缩小到 200 MiB 以内。', 'Choose a video up to 200 MiB.')
    case 415: return tr('格式不支持，请选择 H.264 或 HEVC 编码的 MP4、MOV 视频。', 'Choose an MP4 or MOV encoded in H.264 or HEVC.')
    case 422: return tr('请检查视频能否播放，时长需在 1–60 秒内，分辨率不超过 4K。', 'Choose a playable clip of 1–60 seconds up to 4K.')
    case 409: return tr('提交记录不一致，请重新选择视频。', 'Select the video again to start a new upload.')
    case 429: return tr('服务器队列已满，请稍后重试。', 'The queue is full. Please try again later.')
    case 403: return tr('请允许当前网站使用 Cookie 后重试。', 'Allow cookies for this site and try again.')
    default: return tr('上传未确认，请检查网络和服务器后重试。', 'Upload unconfirmed. Check the network and server, then retry.')
  }
}

export function useUpload() {
  const busy = ref(false)
  const loaded = ref(0)
  const total = ref<number>()
  const percent = computed(() => total.value ? Math.min(100, Math.floor(loaded.value * 100 / total.value)) : null)
  const error = ref('')
  const cancelled = ref(false)
  const trace = ref('')
  const rate = ref(0)
  const idle = ref(0)
  let current: AbortController | undefined
  let key = ''

  function reset() {
    error.value = ''
    cancelled.value = false
    // getRandomValues also works on a phone using an HTTP LAN preview.
    key = randomId(16)
    trace.value = ''
  }
  function cancel() {
    current?.abort()
    cancelled.value = true
    busy.value = false
    current = undefined
  }
  async function submit(file: File) {
    if (busy.value) return
    const request = new AbortController()
    current = request
    busy.value = true
    cancelled.value = false
    loaded.value = 0
    total.value = undefined
    error.value = ''
    trace.value = randomId(8)
    idle.value = rate.value = 0
    let lastProgress = performance.now()
    let timedOut = false
    // Measure inactivity, not total upload time. Slow transfers can keep going.
    const timer = window.setInterval(() => {
      if (current !== request) return
      idle.value = Math.floor((performance.now() - lastProgress) / 1000)
      if (idle.value >= 60) {
        timedOut = true
        request.abort()
      }
    }, 1000)
    try {
      const id = await upload(file, key, trace.value, request.signal, event => {
        if (current !== request) return
        if (event.loaded > loaded.value) {
          lastProgress = performance.now()
          idle.value = 0
          rate.value = event.rate || rate.value
        }
        loaded.value = event.loaded
        total.value = event.total
      })
      if (current === request) return id
    } catch (reason) {
      if (current === request) {
        error.value = timedOut
          ? (percent.value === 100
              ? tr('等待服务器确认超时。重试将复用已接收的任务。', 'Confirmation timed out. Retry reuses any accepted job.')
              : tr('上传已停滞 60 秒，视频已保留，可检查网络后重试。', 'No upload progress for 60 seconds. Check the network and retry.'))
          : failure(httpStatus(reason))
      }
    } finally {
      window.clearInterval(timer)
      if (current === request) {
        current = undefined
        busy.value = false
      }
    }
  }
  onBeforeUnmount(cancel)
  return { busy, error, cancelled, loaded, total, percent, trace, idle, rate, reset, submit, cancel }
}
