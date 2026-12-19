import axios from 'axios'
import type { Status, readScene } from '../api/jobs'
import type { Profile } from '../viewer/classroom'

type Manifest = Awaited<ReturnType<typeof readScene>>
interface Saved {
  status: Status
  scene: Manifest
  pending: boolean
}

let opening: Promise<IDBDatabase> | undefined
let registering: Promise<unknown> | undefined
function prepareOfflineViewer() {
  if (import.meta.env.PROD && 'serviceWorker' in navigator) {
    registering ??= navigator.serviceWorker.register('/sw.js').catch(() => {})
  }
}

function database() {
  return opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('splatcam.models', 1)
    request.onupgradeneeded = () => {
      request.result.createObjectStore('jobs')
      request.result.createObjectStore('files')
    }
    request.onsuccess = () => {
      request.result.onversionchange = () => {
        request.result.close()
        opening = undefined
      }
      resolve(request.result)
    }
    request.onerror = () => reject(request.error)
  })
}

async function read<T>(store: string, key?: string): Promise<T> {
  const db = await database()
  return new Promise((resolve, reject) => {
    const table = db.transaction(store).objectStore(store)
    const request = key ? table.get(key) : table.getAll()
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

// One commit for the final manifest and every available profile. Never discard
// another local model to make room when the browser rejects a write.
async function save(item: Saved, files: Map<string, Blob>) {
  const db = await database()
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction(['jobs', 'files'], 'readwrite', { durability: 'strict' })
    tx.oncomplete = () => resolve()
    tx.onabort = () => reject(tx.error)
    try {
      for (const [url, blob] of files) tx.objectStore('files').put(blob, url)
      tx.objectStore('jobs').put(item, item.status.job_id)
    } catch (e) {
      tx.abort()
      reject(e)
    }
  })
}

export async function savedStatuses() {
  const items = await read<Saved[]>('jobs').catch(() => [])
  if (items.length) prepareOfflineViewer()
  return items.map(item => item.status)
}

const transfers = new Map<string, Promise<Blob>>()
const staging = new Map<string, Blob>()
export async function profileBlob(profile: Profile, signal?: AbortSignal, progress?: (loaded: number) => void) {
  const { url, bytes } = profile
  const fromJob = url.startsWith('/api/v1/jobs/')
  if (fromJob) {
    const staged = staging.get(url)
    if (staged) return staged
    const local = await read<Blob | undefined>('files', url).catch(() => undefined)
    if (local?.size === bytes) return local
    const shared = transfers.get(url)
    if (shared) return shared
  }
  const task = axios.get<Blob>(url, {
    responseType: 'blob', timeout: 90000, signal,
    onDownloadProgress: progress && (event => progress(event.loaded)),
  }).then(({ data }) => {
    if (data.size !== bytes) throw new Error('Incomplete SOG file')
    return data
  })
  if (fromJob) transfers.set(url, task)
  try {
    return await task
  } finally {
    transfers.delete(url)
  }
}

async function digest(blob: Blob) {
  const bytes = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, '0')).join('')
}

// Only acknowledge bytes read back from a completed transaction. Plain HTTP
// on a LAN may lack Web Crypto. In that case keep the server's normal TTL.
async function acknowledge(item: Saved) {
  if (!item.pending || !crypto.subtle) return
  const sha256: Record<string, string> = {}
  for (const p of item.scene.profiles) {
    const file = await read<Blob>('files', p.url)
    if (file?.size !== p.bytes || await digest(file) !== p.sha256) return
    sha256[p.id] = p.sha256
  }
  await axios.post('/api/v1/jobs/' + item.status.job_id + '/stored',
    { revision: item.scene.revision, sha256 }, { timeout: 15000 })
  await save({ ...item, pending: false }, new Map())
}

export async function savedModel(id: string) {
  const item = await read<Saved | undefined>('jobs', id).catch(() => undefined)
  if (item?.pending && navigator.onLine) void acknowledge(item).catch(() => {})
  return item
}

const saving = new Map<string, Promise<void>>()
export function archive(status: Status, load: () => Promise<Manifest>) {
  if (!status.archive || status.state !== 'ready') return
  const id = status.job_id
  const existing = saving.get(id)
  if (existing) return existing
  prepareOfflineViewer()
  const files = new Map<string, Blob>()
  const task = (async () => {
    // Avoid downloading unselected profiles if storage is disabled.
    await database()
    if (await savedModel(id)) return
    const scene = await load()
    const release = status.archive === 'release'
    for (const p of scene.profiles) {
      if (release && !p.sha256) return
      const file = await profileBlob(p)
      if (p.sha256 && crypto.subtle && await digest(file) !== p.sha256) return
      files.set(p.url, file)
      staging.set(p.url, file)
    }
    await save({ status, scene, pending: release }, files)
    if (release) await acknowledge(await read<Saved>('jobs', id))
  })().catch(() => {
    // Offline, interrupted or out of quota. Retry when the job or library reopens.
  }).finally(() => {
    for (const url of files.keys()) staging.delete(url)
    saving.delete(id)
  })
  saving.set(id, task)
  return task
}
