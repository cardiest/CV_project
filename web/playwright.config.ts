import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:5182'
export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 90000,
  expect: { timeout: 20000 },
  use: {
    baseURL,
    channel: process.env.CHROME_CHANNEL || 'chrome',
    launchOptions: { args: ['--enable-webgl', '--enable-unsafe-swiftshader'] },
    isMobile: true,
    hasTouch: true,
    viewport: { width: 393, height: 800 },
    locale: 'zh-CN',
    screenshot: 'only-on-failure',
  },
  webServer: {
    command: 'npm run dev -- --host 127.0.0.1 --port 5182 --strictPort',
    env: { JOBS_API: 'http://127.0.0.1:5183', PLAYWRIGHT_TEST: '1' },
    url: baseURL,
  },
})
