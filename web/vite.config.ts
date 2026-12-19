import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { existsSync } from 'node:fs'
import { Agent as HttpAgent } from 'node:http'
import { Agent as HttpsAgent } from 'node:https'

// Keep the sample models in outputs/. Do not expose the directory of raw captures.
const sample = (name: string) => fileURLToPath(
  new URL('../outputs/mobile-viewer-preview/classroom-' + name + '.sog', import.meta.url),
)
const poster = fileURLToPath(new URL('../samples/preview.jpg', import.meta.url))
const samples = [sample('250k'), sample('1m')]
// Keep the browser-facing host so the API can check the POST origin.
const target = process.env.JOBS_API || 'http://127.0.0.1:8016'
// Without an agent the proxy forces Connection: close on every poll.
const Agent = new URL(target).protocol === 'https:' ? HttpsAgent : HttpAgent
const proxy = { '/api': {
  target, changeOrigin: false, agent: new Agent({ keepAlive: true, maxFreeSockets: 8 }),
} }

export default defineConfig({
  plugins: [vue()],
  define: { 'import.meta.env.HAS_CLASSROOM': samples.every(file => existsSync(file)) },
  cacheDir: process.env.PLAYWRIGHT_TEST ? 'node_modules/.vite-test' : 'node_modules/.vite',
  // Discover the lazy viewer ahead of time. Vite can otherwise reload the job
  // page while a user enters the viewer for the first time.
  optimizeDeps: { include: [
    '@playcanvas/supersplat-viewer/viewer', '@playcanvas/supersplat-viewer/settings',
    '@lucide/vue', 'axios', 'vant', 'vant/es/progress/style',
  ] },
  assetsInclude: ['**/*.sog'],
  build: { license: { fileName: 'licenses.md' } },
  server: { proxy, fs: { allow: ['.', poster, ...samples] } },
  preview: { proxy },
})
