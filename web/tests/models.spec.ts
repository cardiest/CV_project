import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'

const job = '/api/v1/jobs/j_stored'
const status = {
  job_id: 'j_stored', state: 'ready', elapsed_ms: 67000, archive: 'release',
  manifest_revision: 2, manifest_url: job + '/manifest.json',
}
const files = ['250k', '1m'].map(name => readFileSync('../outputs/mobile-viewer-preview/classroom-' + name + '.sog'))
const profiles = ['lite', 'quality'].map((id, i) => ({
  id, count: i ? 1000000 : 250000, url: job + '/assets/' + id + '.sog', bytes: files[i].length,
  sha256: createHash('sha256').update(files[i]).digest('hex'),
}))

async function setup(page: Page, corrupt = false, legacy = false) {
  const receipts: unknown[] = []
  const downloads: string[] = []
  const remote = legacy ? { ...status, archive: 'retain' } : status
  await page.route('**/api/v1/jobs', route => route.fulfill({ json: { jobs: [remote] } }))
  await page.route('**' + job, route => route.fulfill({ json: remote }))
  await page.route('**' + status.manifest_url, route => route.fulfill({ json: {
    schema_version: 2, job_id: status.job_id, revision: 2, format: 'sog', sog_version: 3, default_profile: 'lite',
    profiles: legacy ? profiles.map(p => ({ ...p, sha256: undefined })) : profiles,
    camera: { space: 'playcanvas-world', position: [0, 0, 0], target: [-1, 0, 0], fov: 70 },
  } }))
  await page.route('**' + job + '/assets/*', route => {
    const i = route.request().url().endsWith('lite.sog') ? 0 : 1
    downloads.push(profiles[i].id)
    const body = Buffer.from(files[i])
    if (corrupt && i) body[0] ^= 1
    return route.fulfill({ body })
  })
  await page.route('**' + job + '/stored', route => {
    receipts.push(route.request().postDataJSON())
    return route.fulfill({ status: 204 })
  })
  return { receipts, downloads }
}

test('the library saves both models, verifies them and reopens them without the API', async ({ page, context }) => {
  const { receipts, downloads } = await setup(page)
  await page.goto('/library')
  await expect.poll(() => receipts).toEqual([{
    revision: 2, sha256: { lite: profiles[0].sha256, quality: profiles[1].sha256 },
  }])
  expect(downloads).toEqual(['lite', 'quality'])
  await page.evaluate(() => localStorage.clear())
  await page.close()
  const tab = await context.newPage()
  const api: string[] = []
  await tab.route('**/api/v1/**', route => {
    api.push(route.request().url())
    return route.abort()
  })
  await tab.goto('/library')
  await tab.getByRole('link', { name: '查看模型' }).tap()
  await expect(tab.locator('[data-profile=lite]')).toHaveAttribute('aria-pressed', 'true')
  await tab.locator('[data-profile=quality]').tap()
  await expect(tab.locator('[data-profile=quality]')).toHaveAttribute('aria-pressed', 'true')
  expect(api.filter(url => url.includes(job) && !url.endsWith('/stored'))).toEqual([])
})

test('old tasks are copied on open and retain the server files', async ({ page }) => {
  const { receipts, downloads } = await setup(page, false, true)
  await page.goto('/library')
  const link = page.getByRole('link', { name: '查看模型' })
  await expect(link).toBeVisible()
  expect(downloads).toEqual([])
  await link.tap()
  await expect(page.locator('[data-profile=lite]')).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => page.evaluate(async () => {
    const modulePath = '/src/stores/models.ts'
    const { savedStatuses } = await import(modulePath)
    return (await savedStatuses()).length
  })).toBe(1)
  expect(downloads).toEqual(['lite', 'quality'])
  expect(receipts).toEqual([])
})

for (const failure of ['digest', 'quota']) {
  test('no receipt on ' + failure + ' failure', async ({ page }) => {
    if (failure === 'quota') await page.addInitScript(() => {
      IDBObjectStore.prototype.put = () => { throw new DOMException('full', 'QuotaExceededError') }
    })
    const { receipts, downloads } = await setup(page, failure === 'digest')
    await page.goto('/jobs/j_stored')
    await expect.poll(() => downloads).toEqual(['lite', 'quality'])
    // Wait for the digest/write path by joining the current archive operation.
    await page.evaluate(async () => {
      const modulePath = '/src/stores/models.ts'
      const { archive } = await import(modulePath)
      await archive({ state: 'ready', job_id: 'j_stored', archive: 'release' }, () => Promise.reject())
    })
    expect(receipts).toEqual([])
    await page.getByRole('link', { name: '查看 3D 场景' }).tap()
    await expect(page.locator('[data-profile=lite]')).toHaveAttribute('aria-pressed', 'true')
  })
}
