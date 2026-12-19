import { onBeforeUnmount, ref, shallowRef } from 'vue'
import { tr } from '../ui'

export function useCapture() {
  const file = shallowRef<File>()
  const preview = ref('')
  const seconds = ref(0)
  const unplayable = ref(false)
  const invalid = ref('')
  function clear() {
    if (preview.value) URL.revokeObjectURL(preview.value)
    file.value = undefined
    preview.value = ''
    seconds.value = 0
    invalid.value = ''
    unplayable.value = false
  }
  function choose(event: Event) {
    const input = event.target as HTMLInputElement
    const selected = input.files?.[0]
    input.value = ''
    if (!selected) return false
    if (!selected.size || (selected.type && !selected.type.startsWith('video/'))) {
      invalid.value = tr('请选择非空视频文件。', 'Choose a non-empty video file.')
      return false
    }
    if (selected.size > 200 * 1024 * 1024) {
      invalid.value = tr('请选择 200 MiB 以内的视频。', 'Choose a video up to 200 MiB.')
      return false
    }
    clear()
    preview.value = URL.createObjectURL(selected)
    file.value = selected
    return true
  }
  function metadata(event: Event) {
    const video = event.target as HTMLVideoElement
    if (video.src !== preview.value || !Number.isFinite(video.duration)) return
    seconds.value = video.duration
    if (seconds.value > 60 || seconds.value < 1) {
      invalid.value = tr('视频需在 1–60 秒内，请剪辑或重新选择。', 'Trim or choose a clip between 1 and 60 seconds.')
    }
  }
  onBeforeUnmount(clear)
  return { file, preview, invalid, unplayable, seconds, choose, clear, metadata }
}
