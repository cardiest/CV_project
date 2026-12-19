import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

// Keep the sample models in outputs/. Do not expose the directory of raw captures.
const sample = (name: string) => fileURLToPath(
  new URL('../outputs/mobile-viewer-preview/classroom-' + name + '.sog', import.meta.url),
)

export default defineConfig({
  plugins: [vue()],
  assetsInclude: ['**/*.sog'],
  build: { license: { fileName: 'licenses.md' } },
  server: { fs: { allow: ['.', sample('250k'), sample('1m')] } },
})
