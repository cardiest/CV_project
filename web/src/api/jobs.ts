import axios, { type AxiosProgressEvent } from 'axios'
import type { Scene } from '../viewer/classroom'
import { archive } from '../stores/models'

export const stages = ['queued', 'extracting', 'reconstructing', 'packing', 'ready'] as const
export type State = typeof stages[number] | 'failed' | 'expired'
export interface Status {
  job_id: string
  state: State
  elapsed_ms: number
  created_ms?: number
  updated_at?: string
  queue_position?: number
  progress?: { completed: number, total: number, unit: string }
  manifest_revision?: number
  manifest_url?: string
  archive?: 'release' | 'retain'
  warning?: { code: string, message: string }
  error?: { code: string, message: string }
}

const client = axios.create({ baseURL: '/api/v1', timeout: 15000 })
export const httpStatus = (e: unknown) => axios.isAxiosError(e) ? e.response?.status : undefined
export async function upload(file: File, token: string, trace: string, signal: AbortSignal,
  report: (event: AxiosProgressEvent) => void) {
  await client.get('/session', { signal })
  const body = new FormData()
  body.append('video', file)
  const response = await client.post('/jobs', body, {
    signal, adapter: 'xhr', timeout: 0, headers: { 'Idempotency-Key': token, 'X-Upload-Id': trace },
    onUploadProgress: report,
  })
  const id = response.data?.job_id
  if (response.status !== 202 || typeof id !== 'string' || !/^[\w-]+$/.test(id)) {
    throw new Error('Missing upload confirmation')
  }
  return id
}

export function isStatus(value: unknown): value is Status {
  const s = value as Status
  return typeof s?.job_id === 'string' && /^[\w-]+$/.test(s.job_id) &&
    [...stages, 'failed', 'expired'].includes(s.state) && Number.isFinite(s.elapsed_ms)
}

export async function readHistory(signal: AbortSignal) {
  const { data } = await client.get('/jobs', { signal })
  if (!Array.isArray(data.jobs) || !data.jobs.every(isStatus)) throw new Error('Invalid history')
  const jobs = data.jobs as Status[]
  // Backfill jobs that finished while the task page was closed, one at a time.
  void (async () => {
    for (const status of jobs) {
      if (signal.aborted) break
      if (status.archive !== 'release') continue
      await archive(status, () => readScene(status, new AbortController().signal, '', ''))
    }
  })()
  return jobs
}

export async function readStatus(id: string, signal: AbortSignal, trace: string) {
  const { data } = await client.get<Status>('/jobs/' + id, { signal, headers: { 'X-Poll-Id': trace } })
  if (!isStatus(data) || data.job_id !== id) throw new Error('Invalid job status')
  return data
}

export async function readScene(status: Status, signal: AbortSignal, name: string, trace: string): Promise<Scene & { revision: number }> {
  const base = '/api/v1/jobs/' + status.job_id
  if (status.manifest_url !== base + '/manifest.json') throw new Error('Invalid manifest URL')
  const { data } = await axios.get(status.manifest_url, { signal, timeout: 15000, headers: { 'X-Poll-Id': trace } })
  const vector = (v: unknown) => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite)
  if (data.schema_version !== 2 || data.job_id !== status.job_id || data.format !== 'sog' ||
      data.sog_version !== 3 || data.default_profile !== 'lite' || !Number.isSafeInteger(data.revision) ||
      data.revision < (status.manifest_revision ?? 1) || data.camera?.space !== 'playcanvas-world' ||
      !vector(data.camera.position) || !vector(data.camera.target) || !Number.isFinite(data.camera.fov) ||
      data.camera.fov <= 0 || data.camera.fov >= 180 || !Array.isArray(data.profiles) ||
      data.profiles.length < 1 || data.profiles.length > 2) throw new Error('Invalid scene')
  const profiles = data.profiles as Scene['profiles']
  for (const [i, p] of profiles.entries()) {
    if (p.id !== (i ? 'quality' : 'lite') || p.url !== base + '/assets/' + p.id + '.sog' ||
        !Number.isSafeInteger(p.bytes) || p.bytes <= 0 || !Number.isSafeInteger(p.count) || p.count <= 0 ||
        (p.sha256 !== undefined && !/^[a-f0-9]{64}$/.test(p.sha256))) {
      throw new Error('Invalid scene profile')
    }
  }
  return { name, camera: data.camera, profiles, revision: data.revision }
}
