// Run with Playwright and a local Chrome installation against the running portal and API.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const baseURL = process.env.PORTAL_URL || 'http://127.0.0.1:5173'
const screenshots = process.env.PORTAL_SCREENSHOTS

async function test() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    const page = await browser.newPage({ baseURL, reducedMotion: 'reduce' })
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    page.setDefaultTimeout(6000)
    const get = selector => page.locator(selector)
    const shot = async (name, fullPage = false) => {
      if (screenshots) await page.screenshot({ path: screenshots + '/' + name + '.png', fullPage })
    }
    const ready = () => get('#stages-title').locator('..').and(get('[aria-busy="false"]')).waitFor()
    const response = page.waitForResponse(res => res.url().endsWith('/api/v1/portal/home'))
    await page.goto('/')
    const { data } = await (await response).json()
    await ready()
    const metrics = ['subject_count', 'stage_count', 'question_count', 'interview_question_count']
    assert.deepEqual(await get('.hero dd [aria-hidden]').allTextContents(),
      metrics.map(key => data[key].toLocaleString('zh-CN')))
    assert.equal(await get('.stages a').count(), data.stages.length)
    for (const width of [1440, 1024, 821, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 })
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'overflow at ' + width)
      if ([390, 1440].includes(width)) await shot('home' + width, true)
    }
    await page.setViewportSize({ width: 390, height: 844 })
    await get('.guide-link').click()
    await get('dialog[open]').waitFor()
    await page.keyboard.press('Escape')
    await get('dialog').waitFor({ state: 'hidden' })
    await get('.guide-link').click()
    await get('dialog a').click()
    await get('.placeholder').waitFor()
    assert.equal(new URL(page.url()).pathname, '/routes')
    await get('.placeholder a').click()
    await ready()
    const links = await get('.home a, .footer-group a, .site-header nav a').evaluateAll(
      items => [...new Set(items.map(a => a.getAttribute('href')))].filter(href => href !== '/' && href !== '/login'))
    for (const href of links) {
      await get('a[href="' + href + '"]').first().click()
      await get('.placeholder').waitFor()
      assert.equal(page.url(), new URL(href, baseURL).href)
      assert.notEqual(await get('.placeholder h1').textContent(), '页面不存在')
      await get('.placeholder a').click()
      await ready()
    }
    await get('.account-links a').click()
    await get('#student-username').waitFor()
    await get('.ys-login-bottom a[href="/register"]').click()
    await get('.placeholder').waitFor()
    await page.reload()
    assert.equal(await get('.placeholder h1').textContent(), '学员注册')
    await page.goto('/unknown-page')
    assert.equal(await get('.placeholder h1').textContent(), '页面不存在')

    // Simulate public service failure, retry and publication without modifying the database.
    const endpoint = '**/api/v1/portal/home'
    await page.route(endpoint, route => route.fulfill({ status: 503, json: { code: 'UNAVAILABLE' } }))
    await page.goto('/')
    await get('.stats-error button').waitFor()
    assert.equal(await get('.hero dd').first().locator('[aria-hidden]').textContent(), '—')
    await page.unroute(endpoint)
    const fixture = { subject_count: 1, stage_count: 1, question_count: 2, interview_question_count: 0,
      stages: [{ id: 101, name: '阶段测试', subject_id: 99, subject_name: '测试学科', question_count: 2 }] }
    await page.route(endpoint, route => route.fulfill({ json: { code: 'OK', data: fixture } }))
    await get('.stats-error button').click()
    await ready()
    await get('.stages a').waitFor()
    assert.equal(await get('#stages-title').innerText(), '热门阶段')
    assert.equal(await get('.stages a').getAttribute('href'), '/questions?subject_id=99&stage_id=101')
    assert.deepEqual(errors, [])
    console.log('PASS', links.length, 'links, 6 widths, guide, guest login, direct navigation, 404, retry, published stages')
  } finally {
    await browser.close()
  }
}
test().catch(error => { console.error(error); process.exitCode = 1 })
