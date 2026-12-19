import { defineStore } from 'pinia'
import { ref, shallowRef } from 'vue'
import type { Status, readScene } from '../api/jobs'

export const useJob = defineStore('job', () => {
  const id = ref('')
  try { id.value = sessionStorage.getItem('job_id') || '' } catch { /* Storage disabled. */ }
  const status = shallowRef<Status>()
  const scene = shallowRef<Awaited<ReturnType<typeof readScene>>>()
  function open(next: string) {
    if (id.value !== next) {
      status.value = undefined
      scene.value = undefined
    }
    id.value = next
    try { sessionStorage.setItem('job_id', next) } catch { /* Keep the in-memory job. */ }
  }
  function forget() {
    try { sessionStorage.removeItem('job_id') } catch { /* Storage disabled. */ }
    id.value = ''
    scene.value = undefined
    status.value = undefined
  }
  return { id, status, scene, open, forget }
})
