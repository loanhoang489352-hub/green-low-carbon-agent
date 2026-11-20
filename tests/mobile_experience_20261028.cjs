const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
const artifacts = path.join(__dirname, '.artifacts', 'mobile-experience-20261028');
let activeBrowser;
fs.mkdirSync(artifacts, { recursive: true });
// Independent browser context and synthetic API only. Never opens production.
async function fixture(browser, guest = false) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  if (!guest) await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'synthetic-token');
    localStorage.setItem('green_agent_account_id', 'synthetic-account');
    localStorage.setItem('green_agent_user_id', 'synthetic-user');
  });
  const page = await context.newPage(), errors = [], calls = [];
  let commit = 'saved', failChat = false, failRead = false;
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const req = route.request(), u = new URL(req.url()), p = u.pathname;
    if (u.origin !== 'https://mobile-experience.test') return route.abort();
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    let data = {};
    if (p === '/api/auth/check') data = { valid: true, username: '合成账户名称很长也不能挤掉操作', user_id: 'synthetic-user' };
    else if (p.startsWith('/api/personalization/')) {
      if (failRead) return route.fulfill({ status: 503, contentType: 'application/json', body: '{}' });
      data = { context: { profile_revision: 'synthetic-r1', household_summary: { summary: '合成家庭资料', fields: [
        { name: 'family_size', label: '家庭人数', value: 3, status: 'confirmed', source: 'chat_explicit' }
      ] } } };
    } else if (p.startsWith('/api/profile/')) data = { profile: {}, domain_summary: { domains: {} } };
    else if (p === '/api/chat/capabilities') data = { transport: 'sse' };
    else if (p === '/api/chat/stream-trace') {
      calls.push(req.postDataJSON());
      if (failChat) { failChat = false; return route.fulfill({ status: 503, contentType: 'application/json', body: '{"message":"合成服务暂忙"}' }); }
      return route.fulfill({ contentType: 'text/event-stream', body: 'event: done\ndata: ' + JSON.stringify({
        message: '合成建议已准备好', conversation_id: 'synthetic-conversation',
        personalization: { profile_commit: { status: commit, updated_fields: commit === 'saved' ? ['family_size'] : [] } }
      }) + '\n\n' });
    } else if (p === '/api/conversations') data = { conversations: [{ conversation_id: 'synthetic-old', preview: '合成历史', message_count: 2 }] };
    else if (p === '/api/conversation/history') data = { history: [{ role: 'assistant', content: '合成历史回答' }] };
    else if (p === '/api/map/config') data = { interactive: false, code: 'MAP_JS_DISABLED' };
    else if (p === '/api/health') data = { status: 'healthy' };
    else if (p === '/api/rag/stats') data = { enabled: false };
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify(data) });
  });
  await page.goto('https://mobile-experience.test/');
  await page.locator(guest ? '#header-user-area .auth-btn' : '#header-user-area .auth-username').waitFor({ state: 'attached' });
  return { context, page, errors, calls, setCommit: value => commit = value, failChat: () => failChat = true, failRead: value => failRead = value };
}
async function assertViewport(page, label, width, height) {
  await page.setViewportSize({ width, height });
  await page.waitForTimeout(50);
  const metrics = await page.evaluate(() => {
    const input = document.getElementById('message-input').getBoundingClientRect();
    const send = document.querySelector('.send-btn').getBoundingClientRect();
    return { scroll: document.documentElement.scrollWidth, width: innerWidth, height: innerHeight,
      input: { top: input.top, bottom: input.bottom, width: input.width },
      send: { top: send.top, bottom: send.bottom, right: send.right, width: send.width },
      font: parseFloat(getComputedStyle(document.getElementById('message-input')).fontSize) };
  });
  assert(metrics.scroll <= width + 1, `${label} no document overflow: ${JSON.stringify(metrics)}`);
  assert(metrics.input.width >= 110, `${label} usable text entry width`);
  assert(metrics.send.bottom <= height + 1 && metrics.send.top >= 0 && metrics.send.right <= width + 1, `${label} visible send: ${JSON.stringify(metrics)}`);
  if (width <= 760) assert(metrics.font >= 16, 'mobile input avoids focus zoom');
  await page.screenshot({ path: path.join(artifacts, label + '.png') });
}
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  activeBrowser = browser;
  const t = await fixture(browser);
  try {
    if (process.env.CAPTURE_BASELINE) {
      await t.page.screenshot({ path: path.join(artifacts, 'baseline-390.png') });
      console.log('Captured pre-change baseline');
    }
    assert.equal(await t.page.locator('#welcome .task-entry').count(), 2, 'two main task entries');
    await t.page.getByRole('button', { name: /低碳出行.*通勤/ }).click();
    assert.match(await t.page.locator('#message-input').inputValue(), /低碳出行/);
    assert.equal(t.calls.length, 0, 'entry only drafts, never sends');
    await t.page.locator('#message-input').fill('我已有自己的草稿');
    await t.page.getByRole('button', { name: /家庭节能.*节电/ }).click();
    assert.equal(await t.page.locator('#message-input').inputValue(), '我已有自己的草稿', 'existing draft preserved');
    await t.page.locator('#message-input').fill('');
    await t.page.getByRole('button', { name: /家庭节能.*节电/ }).click();
    assert.match(await t.page.locator('#message-input').inputValue(), /家庭节能/);
    console.log('PASS task entries create editable drafts and preserve existing text');

    await t.page.locator('#header-more summary').click();
    assert(await t.page.locator('#browser-location-button').isVisible());
    assert(await t.page.getByRole('button', { name: /设置/, exact: false }).first().isVisible());
    assert(await t.page.locator('#lang-switcher-select').isVisible());
    await t.page.keyboard.press('Escape');
    assert.equal(await t.page.locator('#header-more').getAttribute('open'), null);
    await t.page.locator('#header-more summary').click();
    await t.page.locator('.tab[data-tab="chat"]').click();
    assert.equal(await t.page.locator('#header-more').getAttribute('open'), null);
    console.log('PASS compact more controls retain settings, location and language; Escape/outside close');

    await t.page.locator('#message-input').fill('');
    await t.page.waitForTimeout(3100);
    for (const [name, w, h] of [['welcome-320', 320, 568], ['welcome-390', 390, 844], ['welcome-430', 430, 932], ['welcome-desktop', 1280, 960]]) {
      await assertViewport(t.page, name, w, h);
    }
    await t.page.setViewportSize({ width: 390, height: 844 });
    await t.page.locator('#message-input').fill('合成输入法内容');
    await t.page.locator('#message-input').dispatchEvent('keydown', { key: 'Enter', isComposing: true, keyCode: 229 });
    assert.equal(t.calls.length, 0, 'composition Enter does not submit');
    await t.page.locator('.send-btn').click();
    await t.page.waitForFunction(() => !_isSending);
    assert.equal(t.calls.length, 1);
    await t.page.locator('#profile-commit-status').waitFor({ state: 'visible' });
    assert.match(await t.page.locator('#profile-commit-status').innerText(), /已保存/);
    await t.page.locator('#profile-commit-status button').click();
    assert(await t.page.locator('#profile-tab').isVisible());
    await t.page.locator('.tab[data-tab="chat"]').click();
    t.setCommit('failed');
    await t.page.locator('#message-input').fill('合成家庭资料补充');
    await t.page.locator('.send-btn').click();
    await t.page.waitForFunction(() => !_isSending);
    assert.match(await t.page.locator('#profile-commit-status').innerText(), /未保存/);
    assert.doesNotMatch(await t.page.locator('#profile-commit-status').innerText(), /已保存/);
    await t.page.waitForTimeout(3100);
    assert(await t.page.locator('#profile-commit-status').isVisible(), 'failure receipt survives transient toast');
    console.log('PASS IME Enter guard, successful receipt, profile shortcut and persistent failed-save receipt');

    await t.page.evaluate(() => {
      addMessage('assistant', '# 合成绿色出行建议\n\n先比较公共交通和步行接驳。\n\n| 方案 | 时间 | 说明 |\n| --- | --- | --- |\n| 公共交通 | 45分钟 | ' + 'SyntheticVeryLongToken'.repeat(30) + ' |\n\n' + '合成长文本边界。'.repeat(90));
      document.getElementById('message-input').value = '多行输入\n第二行\n第三行\n第四行';
      document.getElementById('message-input').dispatchEvent(new Event('input'));
    });
    for (const [name, w, h] of [['answer-320', 320, 568], ['answer-390', 390, 844], ['answer-430', 430, 932], ['keyboard-short', 390, 500], ['landscape', 844, 390], ['answer-desktop', 1280, 960]]) {
      await assertViewport(t.page, name, w, h);
    }
    assert(await t.page.locator('.answer-table').count() > 0);
    assert.equal(await t.page.locator('#eco-companion').evaluate(el => { const d=getComputedStyle(el).display; return d; }), 'grid');
    await t.page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await t.page.locator('#eco-companion').evaluate(el => getComputedStyle(el).display), 'none', 'mobile decoration cannot cover answers');
    console.log('PASS 320/390/430, desktop, equivalent keyboard and rotation with long content/multiline input');

    await t.page.evaluate(() => addMessage('assistant', '合成跨城方案，铁路票价和碳排尚待确认。', [], [], [], {
      origin: '合成城市甲', destination: '合成城市乙', routes: [{ type: '公共交通（含铁路）', distance_km: null, duration_min: null, cost_yuan: null, carbon_kg: null }]
    }));
    const rail = t.page.locator('.travel-route[data-mode="公共交通（含铁路）"]');
    assert.match(await rail.innerText(), /公共交通（含铁路）/);
    assert.equal(await rail.locator('[title="距离"]').innerText(), '📏 信息不足');
    assert.equal(await rail.locator('[title="时长"]').innerText(), '⏱️ 信息不足');
    assert.match(await rail.locator('[title="碳排放"]').innerText(), /信息不足/);
    await t.page.locator('#chat-container').evaluate(el => el.scrollTop = el.scrollHeight);
    await assertViewport(t.page, 'rail-card-390', 390, 844);
    console.log('PASS railway labels remain intact and unavailable metrics are not displayed as zero');

    t.failChat(); await t.page.locator('#message-input').fill('合成失败后重试');
    await t.page.locator('.send-btn').click(); await t.page.waitForFunction(() => !_isSending);
    assert(await t.page.locator('.retry-btn').last().isVisible());
    await t.page.locator('.retry-btn').last().click(); await t.page.waitForFunction(() => !_isSending);
    t.failRead(true);
    await t.page.evaluate(() => refreshProfileAfterChat({personalization: {profile_commit: {status: 'saved'}}}, identityEpoch));
    assert.match(await t.page.locator('#profile-commit-status').innerText(), /已保存/);
    assert.match(await t.page.locator('#profile-refresh-status').innerText(), /读取失败/);
    await t.page.evaluate(() => clearAuthSession());
    assert.equal(await t.page.locator('#profile-commit-status').isVisible(), false, 'receipt cleared on identity reset');
    assert.deepEqual(t.errors, []);
    console.log('PASS 503 retry, read failure distinct from commit, identity clears receipt and no page exceptions');
  } finally { await t.context.close(); }
  const g = await fixture(browser, true);
  try {
    await assertViewport(g.page, 'guest-320', 320, 568);
    await g.page.locator('#header-user-area .auth-btn').click();
    assert(await g.page.locator('#auth-modal-overlay').isVisible());
    assert.deepEqual(g.errors, []);
    console.log('PASS anonymous mobile entry and login remain available');
  } finally { await g.context.close(); await browser.close(); }
})().catch(async error => { console.error(error); await activeBrowser?.close(); process.exitCode = 1; });
