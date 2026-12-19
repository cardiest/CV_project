import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { isStatus, type Status } from '../api/jobs'
import { savedStatuses } from './models'

interface Entry {
  job_id: string
  state: Status['state']
  created_ms: number
  elapsed_ms: number
  name?: string
  size?: number
  manifest_revision?: number
  updated_at?: string
  unavailable?: boolean
}

// Use one small record per job. Multiple tabs can save different jobs without
// rewriting a shared array. Neither the video nor the session token is stored.
const prefix = 'splatcam.job.v1.'
export const useLibrary = defineStore('library', () => {
  const records = ref<Partial<Record<string, Entry>>>({})
  const persistent = ref(true)
  const entries = computed(() => Object.values(records.value).filter((e): e is Entry => !!e)
    .sort((a, b) => b.created_ms - a.created_ms))

  function read() {
    try {
      for (const key of Object.keys(localStorage)) {
        if (!key.startsWith(prefix)) continue
        try {
          const entry: Entry = JSON.parse(localStorage.getItem(key) || 'null')
          if (isStatus(entry) && Number.isFinite(entry.created_ms) && key === prefix + entry.job_id) {
            records.value[key] = entry
          }
        } catch { /* Ignore an incomplete entry without losing the other jobs. */ }
      }
    } catch { persistent.value = false }
  }
  read()
  void savedStatuses().then(items => items.forEach(update))

  function write(entry: Entry) {
    const key = prefix + entry.job_id
    records.value[key] = entry
    try {
      localStorage.setItem(key, JSON.stringify(entry))
    } catch { persistent.value = false }
  }
  function accept(id: string, file: File) {
    const previous = records.value[prefix + id]
    write({ job_id: id, state: 'queued', created_ms: Date.now(), elapsed_ms: 0,
      ...previous, name: file.name, size: file.size })
  }
  function update(s: Status) {
    const old = records.value[prefix + s.job_id]
    if (old?.updated_at && s.updated_at && Date.parse(old.updated_at) > Date.parse(s.updated_at)) return
    write({
      job_id: s.job_id, state: s.state, created_ms: s.created_ms ?? old?.created_ms ?? Date.now() - s.elapsed_ms,
      elapsed_ms: s.elapsed_ms, updated_at: s.updated_at, manifest_revision: s.manifest_revision,
      name: old?.name, size: old?.size,
    })
  }
  function unavailable(id: string) {
    const old = records.value[prefix + id]
    if (old) write({ ...old, unavailable: true })
  }
  return { entries, persistent, read, accept, update, unavailable }
})
