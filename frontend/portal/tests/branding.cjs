// Public settings responses are simulated in the browser. No administrative writes.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const portal = process.env.PORTAL_URL || 'http://127.0.0.1:5173'
const admin = process.env.ADMIN_URL || 'http://127.0.0.1:5174/admin'
const png = path.resolve(__dirname, '../../shared/src/assets/default-logo.png')

async function test() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
    page.setDefaultTimeout(5500)
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    let data = { name: '测试平台甲', description: '平台简介', logo_file_id: 101, avatar_file_id: null }
    await page.route('**/api/v1/platform/settings', route => data
      ? route.fulfill({ json: { code: 'OK', data } })
      : route.fulfill({ status: 503, json: { code: 'ERROR' } }))
    await page.route('**/api/v1/platform/files/*', route => route.request().url().endsWith('/404')
      ? route.fulfill({ status: 404 })
      : route.fulfill({ path: png, contentType: 'image/png' }))

    async function check(name, id, title) {
      await page.waitForFunction(({ name, id, title }) => {
        const images = [...document.querySelectorAll('img.ys-brand-mark')]
        const icon = document.querySelector('link[rel="icon"]').href
        const source = id ? '/api/v1/platform/files/' + id : 'default-logo'
        return document.title === title + ' - ' + name && images.length === 2 &&
          icon.includes(source) && images.every(img => img.src === icon && img.naturalWidth > 0)
      }, { name, id, title })
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    }
    async function refresh() {
      const response = page.waitForResponse(r => r.url().endsWith('/api/v1/platform/settings'))
      await page.evaluate(() => window.dispatchEvent(new Event('focus')))
      await response
    }

    await page.goto(portal + '/home')
    await check(data.name, 101, '首页')
    await page.locator('.guide-link').click()
    data = { ...data, name: '测试平台乙', logo_file_id: 102 }
    await refresh()
    await check(data.name, 102, '首页')
    assert.equal(await page.locator('#guide-title').textContent(), '欢迎来到' + data.name)
    await page.keyboard.press('Escape')
    assert.deepEqual(await page.locator('.brand span').allTextContents(), [data.name, data.name])
    await page.locator('.site-header a[href="/routes"]').click()
    await check(data.name, 102, '学习路线')
    await page.locator('.account-links a').click()
    await check(data.name, 102, '学员登录')
    assert.equal(await page.locator('.ys-auth-brand span').textContent(), data.name)
    assert.ok((await page.locator('.ys-auth-footer').textContent()).includes(data.name))

    data = { ...data, name: '很长的测试名称'.repeat(8), logo_file_id: null }
    await refresh()
    await check(data.name, null, '学员登录')
    await page.goto(portal + '/home')
    await check(data.name, null, '首页')
    data = { ...data, name: '图片不可用', logo_file_id: 404 }
    await refresh()
    await check(data.name, null, '首页')
    data = null
    await refresh()
    await check('图片不可用', null, '首页')
    await page.reload()
    await check('学习平台', null, '首页')
    data = { name: '恢复测试', description: '', logo_file_id: 103, avatar_file_id: null }
    await refresh()
    await check(data.name, 103, '首页')
    await page.goto(admin + '/login')
    await check(data.name + '后台', 103, '管理员登录')
    assert.deepEqual(errors, [])
    console.log('PASS branding, live refresh, favicon, long names, both login pages, offline recovery')
  } finally {
    await browser.close()
  }
}
test().catch(error => { console.error(error); process.exitCode = 1 })
