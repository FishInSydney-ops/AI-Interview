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
    await page.goto('/')
    await get('#student-username').waitFor()
    assert.equal(new URL(page.url()).pathname, '/login')
    assert.equal(await get('.strength').count(), 0)
    assert.equal(await get('.guide-link, dialog[open]').count(), 0)
    const response = page.waitForResponse(res => res.url().endsWith('/api/v1/portal/home'))
    await get('.ys-login-bottom a[href="/home"]').click()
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
    await get('.learning h1').waitFor()
    assert.equal(new URL(page.url()).pathname, '/routes')
    await get('.learning-banner a').click()
    await ready()
    const links = await get('.home a, .footer-group a, .site-header nav a').evaluateAll(
      items => [...new Set(items.map(a => a.getAttribute('href')))].filter(href => href !== '/home' && href !== '/login'))
    for (const href of links) {
      await get('a[href="' + href + '"]').first().click()
      if (href === '/routes') {
        await get('.learning h1').waitFor()
        await get('.learning-banner a').click()
        await ready()
        continue
      }
      if (href.startsWith('/questions')) {
        await get('.questions-page h1').waitFor()
        await get('.qb-banner nav a').click()
        await ready()
        continue
      }
      if (href.startsWith('/practice')) {
        await get('.practice-page h1').waitFor()
        await get('.pr-banner nav a').click()
        await ready()
        continue
      }
      if (href === '/mistakes') {
        await get('.mistakes-page h1').waitFor()
        await get('.mk-banner nav a').click()
        await ready()
        continue
      }
      if (href.startsWith('/interview')) {
        await get('.iv-page h1').waitFor()
        await get('.iv-banner nav a').click()
        await ready()
        continue
      }
      if (href === '/profile') {
        await get('#student-username').waitFor()
        assert.equal(new URL(page.url()).searchParams.get('redirect'), '/profile')
        await get('.ys-auth-back').click()
        await ready()
        continue
      }
      await get('.placeholder').waitFor()
      assert.equal(page.url(), new URL(href, baseURL).href)
      assert.notEqual(await get('.placeholder h1').textContent(), '页面不存在')
      await get('.placeholder a').click()
      await ready()
    }
    await get('.account-links a').click()
    await get('#student-username').waitFor()
    await get('.ys-login-bottom a[href="/register"]').click()
    await get('#confirm-password').waitFor()
    await page.reload()
    assert.equal(await get('.ys-auth-form-pane h2').textContent(), '学员注册')
    assert.match(await get('.ys-auth-description').innerText(), /用户名注册后不可修改，昵称可在个人中心修改/)
    for (const [password, label, bars] of [
      ['Ab1!', '弱', 1], ['abcdefgh', '弱', 1], ['Abcdefgh', '中', 2],
      ['Abcdef1!', '强', 3], ['Abcdef1', '弱', 1], ['', '—', 0],
    ]) {
      await get('#student-password').fill(password)
      assert.equal(await get('.strength').innerText(), '密码强度 ' + label)
      assert.equal(await get('.strength .filled').count(), bars)
    }
    await page.goto('/unknown-page')
    assert.equal(await get('.placeholder h1').textContent(), '页面不存在')

    // Simulate public service failure, retry and publication without modifying the database.
    const endpoint = '**/api/v1/portal/home'
    await page.route(endpoint, route => route.fulfill({ status: 503, json: { code: 'UNAVAILABLE' } }))
    await page.goto('/home')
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
    // Check the landing page for each session type without creating any accounts.
    const me = '**/api/v1/portal/me'
    await page.route(me, route => route.fulfill({
      json: { code: 'OK', data: { id: 1, username: '测试学员', nickname: null } },
    }))
    await page.goto('/')
    await get('.student-menu .trigger').waitFor()
    await ready()
    assert.equal(await get('dialog[open]').count(), 0)
    await page.goto('/login')
    await get('.student-menu .trigger').waitFor()
    assert.equal(new URL(page.url()).pathname, '/')
    await page.unroute(me)
    await page.route(me, route => route.fulfill({
      status: 403, json: { code: 'PASSWORD_RESET_REQUIRED', message: '请先设置新密码' },
    }))
    await page.goto('/')
    await get('#new-password').waitFor()
    assert.equal(new URL(page.url()).pathname, '/reset-password')
    assert.equal(await get('.guide-link').count(), 0)
    assert.deepEqual(errors, [])
    console.log('PASS', links.length, 'links, 6 widths, guide, guest login, direct navigation, 404, retry, published stages')
  } finally {
    await browser.close()
  }
}
test().catch(error => { console.error(error); process.exitCode = 1 })
