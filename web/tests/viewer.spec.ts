import { expect, test, type Page } from '@playwright/test'
import type { CameraPose } from '@playcanvas/supersplat-viewer/settings'

const profile = (page: Page, id: string) => page.locator(`[data-profile="${id}"]`)
async function ready(page: Page, id: string) {
  await expect(profile(page, id)).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.stage canvas')).toHaveCount(1)
  await expect(page.locator('.still')).toHaveCount(0)
}

// Read the wrapper's public snapshot through Vue's development-only component
// reference. This keeps test instrumentation out of the production viewer.
function camera(page: Page): Promise<CameraPose> {
  return page.locator('.stage').evaluate((node) => {
    type Stage = { __vueParentComponent: { exposed: { snapshot(): CameraPose } } }
    return (node as unknown as Stage).__vueParentComponent.exposed.snapshot()
  })
}

function drift(a: CameraPose, b: CameraPose) {
  const values = (c: CameraPose) => [...c.position, ...c.target, c.fov]
  return Math.max(...values(a).map((n, i) => Math.abs(n - values(b)[i])))
}

async function gesture(page: Page, action: 'orbit' | 'pan' | 'pinch') {
  const client = await page.context().newCDPSession(page)
  for (let i = 0; i <= 10; i++) {
    const points = {
      orbit: [{ x: 140 + 4 * i, y: 380 - i, id: 1 }],
      pan: [{ x: 145 + 2 * i, y: 380, id: 1 }, { x: 245 + 2 * i, y: 380, id: 2 }],
      pinch: [{ x: 145 - 2 * i, y: 380, id: 1 }, { x: 245 + 2 * i, y: 380, id: 2 }],
    }
    await client.send('Input.dispatchTouchEvent', {
      type: i ? 'touchMove' : 'touchStart',
      touchPoints: points[action],
    })
    await page.waitForTimeout(20)
  }
  await client.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  await client.detach()
  // Allow the orbit controller's momentum to settle before comparing poses.
  await page.waitForTimeout(1200)
}

test('touch orbit, pan and pinch, ten switches, offline interaction and reset', async ({ page, context }) => {
  const requests: string[] = []
  const errors: string[] = []
  page.on('request', r => {
    if (r.url().endsWith('.sog')) requests.push(r.url().split('/').pop()!)
  })
  page.on('pageerror', e => errors.push(e.message))
  await page.goto('/')
  await ready(page, 'lite')
  expect(requests).toEqual(['classroom-250k.sog'])
  const initial = await camera(page)
  await gesture(page, 'orbit')
  const rotated = await camera(page)
  expect(drift(initial, rotated)).toBeGreaterThan(0.01)
  await gesture(page, 'pan')
  const panned = await camera(page)
  expect(drift(rotated, panned)).toBeGreaterThan(0.01)
  await gesture(page, 'pinch')
  const moved = await camera(page)
  expect(drift(panned, moved)).toBeGreaterThan(0.01)

  const client = await context.newCDPSession(page)
  let maxDrift = 0
  for (let i = 0; i < 10; i++) {
    const id = i % 2 ? 'lite' : 'quality'
    await profile(page, id).tap()
    await ready(page, id)
    const delta = drift(moved, await camera(page))
    maxDrift = Math.max(maxDrift, delta)
    expect(delta).toBeLessThan(1e-4)
    if (i === 0) await context.setOffline(true)
    if (i % 2) {
      await client.send('HeapProfiler.collectGarbage')
      const heap = await client.send('Runtime.getHeapUsage')
      console.log(`After ${i+1} switches: ${(heap.usedSize / 1048576).toFixed(1)} MiB JS heap`)
    }
  }
  console.log('Maximum pose difference:', maxDrift)
  await page.getByRole('button', { name: '放大' }).tap()
  await expect.poll(async () => drift(moved, await camera(page))).toBeGreaterThan(0.01)
  await page.getByRole('button', { name: '复位视角' }).tap()
  await expect(profile(page, 'lite')).toHaveAttribute('aria-busy', 'false')
  await ready(page, 'lite')
  expect(drift(initial, await camera(page))).toBeLessThan(1e-4)
  expect(requests).toEqual(['classroom-250k.sog', 'classroom-1m.sog'])
  expect(errors).toEqual([])
})

test('failed and cancelled downloads leave Lite active, retry keeps the latest camera', async ({ page }) => {
  await page.goto('/jobs/classroom/view')
  await ready(page, 'lite')
  const initial = await camera(page)
  const high = profile(page, 'quality')
  const match = '**/classroom-1m.sog'
  await page.route(match, r => r.fulfill({ body: 'incomplete' }), { times: 1 })
  await high.tap()
  await expect(page.getByRole('alert')).toBeVisible()
  await ready(page, 'lite')
  expect(drift(initial, await camera(page))).toBeLessThan(1e-4)

  const aborted = page.waitForEvent('requestfailed', req => req.url().endsWith('1m.sog'))
  await page.route(match, () => {}, { times: 1 })
  await page.getByRole('button', { name: '重试' }).tap()
  await page.getByRole('button', { name: '取消' }).tap()
  await aborted
  await ready(page, 'lite')

  let resume!: () => void
  const download = new Promise<void>(resolve => { resume = resolve })
  await page.route(match, async r => {
    await download
    await r.continue()
  }, { times: 1 })
  await high.tap()
  await expect(high).toHaveAttribute('aria-busy', 'true')
  await gesture(page, 'orbit')
  const changed = await camera(page)
  expect(drift(changed, initial)).toBeGreaterThan(0.01)
  resume()
  await ready(page, 'quality')
  expect(drift(changed, await camera(page))).toBeLessThan(1e-4)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('decode failure restores the original camera and keeps exactly one working canvas', async ({ page }) => {
  await page.goto('/')
  await ready(page, 'lite')
  await gesture(page, 'orbit')
  const before = await camera(page)
  await page.route('**/classroom-1m.sog', r => r.fulfill({ body: Buffer.alloc(11816262) }), { times: 1 })
  await profile(page, 'quality').tap()
  await expect(page.getByRole('alert')).toContainText('已恢复')
  await ready(page, 'lite')
  expect(drift(before, await camera(page))).toBeLessThan(1e-4)
  await page.getByRole('button', { name: '重试' }).tap()
  await ready(page, 'quality')
  expect(drift(before, await camera(page))).toBeLessThan(1e-4)
})

test('a lost WebGL context can be released and restarted offline', async ({ page, context }) => {
  await page.goto('/')
  await ready(page, 'lite')
  await context.setOffline(true)
  await page.locator('.stage canvas').evaluate(canvas => {
    const gl = (canvas as HTMLCanvasElement).getContext('webgl2')!
    gl.getExtension('WEBGL_lose_context')!.loseContext()
  })
  await expect(page.getByRole('alert')).toContainText('图形上下文')
  await expect(page.locator('.stage canvas')).toHaveCount(0)
  await page.getByRole('button', { name: '重试' }).tap()
  await ready(page, 'lite')
})

test.describe('small screens', () => {
  test.use({ locale: 'en-US', viewport: { width: 320, height: 568 } })
  test('keeps both profiles accessible in portrait and landscape', async ({ page }) => {
    await page.goto('/')
    await ready(page, 'lite')
    for (const [width, height] of [[320, 568], [568, 320]]) {
      await page.setViewportSize({ width, height })
      await expect(page.getByRole('button', { name: 'Controls' })).toBeInViewport({ ratio: 1 })
      for (const id of ['lite', 'quality']) {
        await expect(profile(page, id)).toBeInViewport({ ratio: 1 })
      }
      await page.getByRole('button', { name: 'Controls' }).tap()
      await expect(page.getByRole('dialog')).toBeVisible()
      await page.getByRole('button', { name: 'Close' }).tap()
    }
    await profile(page, 'quality').tap()
    await ready(page, 'quality')
  })
})
