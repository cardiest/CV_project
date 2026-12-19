import { createServer } from 'node:http'
import { expect, test, type Page } from '@playwright/test'

const video = '../samples/classroom_rgb.mp4'
const jobs = '/api/v1/jobs'
const job = jobs + '/j_test'
const button = (p: Page, name: string) => p.getByRole('button', { name, exact: true })
async function choose(p: Page, name: string, capture: boolean) {
  const picker = p.waitForEvent('filechooser')
  await button(p, name).tap()
  const input = await picker
  expect(await input.element().getAttribute('accept')).toBe('video/*')
  expect(await input.element().getAttribute('capture')).toBe(capture ? 'environment' : null)
  await input.setFiles(video)
  await expect(p.locator('.file-line')).toContainText('00:33')
}

test('camera and library use distinct inputs, replace locally and release previews', async ({ page }) => {
  const network: string[] = []
  page.on('request', req => network.push(req.url()))
  await page.goto('/')
  await choose(page, '拍摄视频', true)
  const previous = await page.locator('video').getAttribute('src')
  await page.locator('input[capture]').setInputFiles([])
  await expect(page.locator('video')).toHaveAttribute('src', previous!)
  await choose(page, '重新选择', false)
  await expect(page.locator('video')).not.toHaveAttribute('src', previous!)
  await page.locator('input[capture]').setInputFiles({ name: 'empty.mp4', mimeType: 'video/mp4', buffer: Buffer.alloc(0) })
  await expect(page.getByRole('alert')).toContainText('非空')
  await expect(page.locator('video')).toBeVisible()
  await button(page, '移除视频').tap()
  await expect(page.locator('video')).toHaveCount(0)
  expect(network.filter(url => /api\/v1|playcanvas|\.sog|SplatViewer/.test(url))).toEqual([])
  await page.getByRole('link', { name: '查看教室示例' }).tap()
  await expect(page.locator('[data-profile=lite]')).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('link', { name: '返回' }).tap()
  await expect(button(page, '拍摄视频')).toBeVisible()
})

test('real throttled multipart upload, cancellation, retry key, confirmation and session recovery', async ({ page }) => {
  // Stream to a local test socket so Chromium reports real XHR progress.
  const keys: string[] = []
  const uploads: string[] = []
  let received = Buffer.alloc(0)
  let accept!: () => void
  const server = createServer((req, res) => {
    if (req.method === 'POST' && req.url === jobs) {
      keys.push(String(req.headers['idempotency-key']))
      uploads.push(String(req.headers['x-upload-id']))
      const parts: Buffer[] = []
      req.on('data', chunk => parts.push(chunk))
      req.on('end', () => {
        received = Buffer.concat(parts)
        accept = () => {
          res.writeHead(202, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify({ job_id: 'j_test', state: 'queued' }))
        }
      })
    } else if (req.url === job) {
      res.end(JSON.stringify({ job_id: 'j_test', state: 'queued', queue_position: 3, elapsed_ms: 12345 }))
    } else {
      res.writeHead(204).end()
    }
  })
  await new Promise<void>((resolve, reject) => server.once('error', reject).listen(5183, '127.0.0.1', resolve))
  try {
    await page.goto('/')
    await choose(page, '选择本地视频', false)
    const cdp = await page.context().newCDPSession(page)
    await cdp.send('Network.enable')
    await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 10, downloadThroughput: -1, uploadThroughput: 180000 })
    await button(page, '上传并重建').tap()
    await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', /^[1-9]\d?$/)
    await expect.poll(() => keys.length).toBe(1)
    await button(page, '取消上传').tap()
    await expect(page.locator('video')).toBeVisible()
    await button(page, '重试上传').tap()
    await expect(page.getByText('等待服务器确认')).toBeVisible()
    await expect(page).toHaveURL(/\/$/)
    await expect.poll(() => received.length).toBeGreaterThan(605388)
    expect(received.subarray(0, 300).toString()).toContain('name="video"')
    expect(keys).toHaveLength(2)
    expect(keys[0]).toMatch(/^[0-9a-f]{32}$/)
    expect(keys[0]).toBe(keys[1])
    expect(uploads[0]).toMatch(/^[0-9a-f]{16}$/)
    expect(uploads[1]).not.toBe(uploads[0])
    accept()
    await expect(page.getByText('队列位置 3')).toBeVisible()
    await expect(page).toHaveURL(/\/jobs\/j_test$/)
    await page.reload()
    await expect(page.getByText('队列位置 3')).toBeVisible()
    await expect(page.getByRole('link', { name: '新建任务' })).toHaveCount(0)
    await page.getByRole('link', { name: '返回首页' }).tap()
    await expect(page.locator('.limits')).toContainText('最长 60 秒')
    await expect(page.getByText('继续上次任务')).toHaveCount(0)
    await page.getByRole('link', { name: '任务仓库' }).tap()
    await expect(page.locator('.records li')).toHaveCount(1)
    await expect(page.locator('.records')).toContainText('classroom_rgb.mp4')
    await expect(page.locator('.records')).toContainText('排队中')
    await expect(page.getByRole('link', { name: '新建任务' })).toBeVisible()
    await page.getByRole('link', { name: /classroom_rgb\.mp4/ }).tap()
    await expect(page.getByText('队列位置 3')).toBeVisible()
  } finally {
    server.closeAllConnections()
    server.close()
  }
})

test('a stalled upload shows its log ID, stops waiting and keeps the selected video', async ({ page }) => {
  await page.clock.install()
  await page.route('**/api/v1/session', r => r.fulfill({ status: 204 }))
  await page.route('**/api/v1/jobs', () => {})
  await page.goto('/')
  await choose(page, '选择本地视频', false)
  const request = page.waitForRequest('**/api/v1/jobs')
  await button(page, '上传并重建').tap()
  const id = (await request).headers()['x-upload-id']
  await page.clock.fastForward(10000)
  await expect(page.locator('.upload-trace')).toContainText(id)
  await page.clock.fastForward(61000)
  await expect(page.getByRole('alert')).toContainText(/超时|停滞/)
  await expect(button(page, '重试上传')).toBeVisible()
  await expect(page.locator('video')).toBeVisible()
})

test('history imports old jobs, filters entries and survives reopening without the API', async ({ page, context }) => {
  const result = ['failed', 'packing', 'ready'].map((state, i) => ({
    job_id: 'j_old' + i, created_ms: Date.now() + i * 1000, elapsed_ms: 40100, state, manifest_revision: i,
  }))
  await page.route('**/api/v1/jobs', r => r.fulfill({ json: { jobs: result } }))
  await page.goto('/')
  await page.getByRole('link', { name: '任务仓库' }).tap()
  await expect(page.locator('.records li')).toHaveCount(3)
  await expect(page.locator('.records li').first()).toContainText('已完成')
  await button(page, '处理中').tap()
  await expect(page.locator('.records li')).toHaveCount(1)
  await expect(page.getByRole('link', { name: '查看轻量版' })).toHaveAttribute('href', '/jobs/j_old1/view')
  await button(page, '异常').tap()
  await expect(page.locator('.records li')).toContainText('失败')
  const reopened = await context.newPage()
  await page.close()
  await reopened.route('**/api/v1/jobs', r => r.abort())
  await reopened.goto('/library')
  await expect(reopened.getByText(/正在显示本地记录/)).toBeVisible()
  await expect(reopened.locator('.records li')).toHaveCount(3)
  await expect(reopened.getByRole('link', { name: '查看模型' })).toHaveAttribute('href', '/jobs/j_old2/view')
  await reopened.route('**/api/v1/jobs/j_old2', r => r.fulfill({ status: 404 }))
  await reopened.getByRole('link', { name: '查看模型' }).tap()
  await expect(reopened.getByRole('alert')).toContainText('过期')
  await reopened.getByRole('link', { name: '任务仓库' }).tap()
  await expect(reopened.locator('.records li')).toHaveCount(3)
  await expect(reopened.locator('.records li').first()).toContainText('暂不可访问')
})

test('one dropped poll is retried quietly and can be matched with the server log', async ({ page }) => {
  let first = ''
  await page.route('**/api/v1/jobs/j_test', r => {
    if (!first) {
      first = r.request().headers()['x-poll-id']
      return r.fulfill({ status: 503 })
    }
    return r.fulfill({ json: { job_id: 'j_test', state: 'queued', queue_position: 2, elapsed_ms: 1000 } })
  })
  await page.goto('/jobs/j_test')
  await expect(page.locator('.poll-log')).toContainText('HTTP 503')
  expect(first).toMatch(/^[\da-f]{16}$/)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.getByText('队列位置 2')).toBeVisible()
  await page.locator('.poll-log summary').tap()
  await expect(page.locator('.poll-log p')).toContainText(first)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('early Lite, live manifest update without a second scene or automatic High download', async ({ page }) => {
  let revision = 1
  const assets: string[] = []
  await page.route('**/api/v1/jobs/j_test', r => r.fulfill({ json: {
    job_id: 'j_test', state: revision === 1 ? 'packing' : 'ready', elapsed_ms: 48000,
    manifest_revision: revision, manifest_url: job + '/manifest.json',
    progress: { completed: revision, total: 2, unit: 'profiles' },
  } }))
  await page.route('**/api/v1/jobs/j_test/manifest.json', r => r.fulfill({ json: {
    schema_version: 2, job_id: 'j_test', revision, format: 'sog', sog_version: 3, default_profile: 'lite',
    profiles: [
      { id: 'lite', url: job + '/assets/lite.sog', count: 250000, bytes: 3091391 },
      { id: 'quality', url: job + '/assets/quality.sog', count: 1000000, bytes: 11816262 },
    ].slice(0, revision),
    camera: { space: 'playcanvas-world', position: [0, 0, 0], target: [-1, 0, 0], fov: 70 },
  } }))
  await page.route('**/assets/*.sog', r => {
    const id = r.request().url().endsWith('lite.sog') ? '250k' : '1m'
    assets.push(id)
    return r.fulfill({ path: '../outputs/mobile-viewer-preview/classroom-' + id + '.sog' })
  })
  await page.goto('/jobs/j_test')
  await page.getByRole('link', { name: '查看轻量版' }).tap()
  await expect(page.locator('[data-profile=lite]')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('生成中')).toBeVisible()
  const canvas = await page.locator('.stage canvas').elementHandle()
  revision = 2
  await expect(page.locator('[data-profile=quality]')).toBeEnabled()
  expect(await canvas!.evaluate(c => c.isConnected)).toBe(true)
  expect(assets).toEqual(['250k'])
  await page.locator('[data-profile=quality]').tap()
  await expect(page.locator('[data-profile=quality]')).toHaveAttribute('aria-pressed', 'true')
  expect(assets).toEqual(['250k', '1m'])
})

test('upload errors preserve the clip and job errors offer recovery', async ({ page }) => {
  await page.route('**/api/v1/session', r => r.fulfill({ status: 204 }))
  await page.route('**/api/v1/jobs', r => r.fulfill({ status: 415 }))
  await page.goto('/')
  await choose(page, '选择本地视频', false)
  await button(page, '上传并重建').tap()
  await expect(page.getByRole('alert')).toContainText('格式不支持')
  await expect(page.locator('video')).toBeVisible()
  await page.route('**/api/v1/jobs/j_test', r => r.fulfill({ status: 410 }))
  await page.route('**/api/v1/jobs/j_test', r => r.abort(), { times: 2 })
  await page.goto('/jobs/j_test')
  await button(page, '重新连接').tap()
  await expect(page.getByRole('alert')).toContainText('过期')
  await expect(page.getByRole('link', { name: '新建任务' })).toHaveCount(0)
  await page.getByRole('link', { name: '返回首页' }).tap()
  await expect(button(page, '拍摄视频')).toBeVisible()
  await expect(page.getByText('继续上次任务')).toHaveCount(0)
})
