const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');
// Synthetic account, history, GPS and API: no personal browser or provider calls.
async function fixture(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 980 } });
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'test-token');
    localStorage.setItem('green_agent_account_id', 'test-account');
    localStorage.setItem('green_agent_user_id', 'test-user');
    localStorage.setItem('green_agent_conversation_id', 'old-conversation');
  });
  const page = await context.newPage();
  const errors = [], calls = [], histories = [];
  let failures = 0, newCount = 0;
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== 'https://green.test') return route.abort();
    const p = url.pathname;
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    let data = {};
    if (p === '/api/auth/check') data = { valid: true, username: '测试用户', user_id: 'test-user' };
    else if (p === '/api/chat/capabilities') data = { transport: 'sse' };
    else if (p === '/api/conversations') data = { conversations: [{ conversation_id: 'old-conversation', preview: '昨天的出行', message_count: 2 }] };
    else if (p === '/api/conversation/history') {
      histories.push(request.postDataJSON());
      data = request.postDataJSON().conversation_id === 'new-1'
        ? { history: [{ role: 'assistant', content: '本页已保存回答' }] }
        : { history: [{ role: 'user', content: '昨天的出行' }, { role: 'assistant', content: '历史中的回答' }] };
    } else if (p === '/api/chat/stream-trace') {
      const body = request.postDataJSON(); calls.push(body);
      if (failures > 0) { failures--; return route.fulfill({ status: 503, contentType: 'application/json', body: '{"message":"busy"}' }); }
      const cid = body.start_new ? `new-${++newCount}` : body.conversation_id;
      return route.fulfill({ contentType: 'text/event-stream', body: 'event: done\ndata: ' + JSON.stringify({ message: '建议已准备好', conversation_id: cid }) + '\n\n' });
    } else if (p === '/api/models' || p === '/api/models/available') data = { models: [] };
    else if (p === '/api/health') data = { status: 'healthy' };
    else if (p === '/api/rag/stats') data = { enabled: false };
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify(data) });
  });
  await page.goto('https://green.test/');
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('测试用户'));
  return { context, page, errors, calls, histories, failNext: () => failures++ };
}
async function send(test, message) {
  await test.page.locator('#message-input').fill(message);
  await test.page.locator('.send-btn').click();
  await test.page.waitForFunction(() => !_isSending);
}
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const t = await fixture(browser);
  try {
    assert.equal(t.histories.length, 0, 'startup never fetches previous history');
    assert.equal(await t.page.evaluate(() => conversationId), null);
    assert.equal(await t.page.evaluate(() => _forceNewConversation), true);
    await send(t, '第一次打开');
    assert.equal(t.calls[0].start_new, true); assert.equal(t.calls[0].conversation_id, null);
    await send(t, '本页继续');
    assert.equal(t.calls[1].conversation_id, 'new-1'); assert.equal(t.calls[1].start_new, undefined);
    await t.page.reload();
    await t.page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('测试用户'));
    await t.page.getByText('本页已保存回答', {exact:true}).waitFor();
    assert.equal(await t.page.evaluate(() => conversationId), 'new-1');
    assert.deepEqual(t.histories.map(h => h.conversation_id), ['new-1']);
    await send(t, '刷新后继续');
    assert.equal(t.calls[2].conversation_id, 'new-1');
    assert.equal(t.calls[2].start_new, undefined);
    await t.page.locator('#history-toggle-btn').click();
    await t.page.getByText('昨天的出行', { exact: true }).click();
    await t.page.getByText('历史中的回答', { exact: true }).waitFor();
    assert.deepEqual(t.histories.map(h => h.conversation_id), ['new-1', 'old-conversation']);
    await send(t, '继续昨天'); assert.equal(t.calls[3].conversation_id, 'old-conversation');
    assert.equal(t.calls[3].start_new, undefined);
    await t.page.locator('#new-chat-btn').click();
    t.failNext(); await send(t, '失败重试');
    await t.page.locator('.retry-btn').click(); await t.page.waitForFunction(() => !_isSending);
    assert.equal(t.calls[4].start_new, true); assert.equal(t.calls[5].start_new, true);
    assert.equal(t.calls[5].conversation_id, null);
    console.log('PASS: fresh page, continued page, reload, explicit history, failure retry preserve session boundaries');

    const structured = '# 先做这两件事\n\n**推荐**优先乘地铁。\n\n- 少走一段路\n- 出发前查看天气\n\n| 方案 | 时间 |\n| --- | --- |\n| 地铁 | 30分钟 |\n\n> 数字为估算。\n\n```html\n<script>bad()</script>\n```\n\n[报告](/api/reports/by-user/demo/2026/10/plan_demo.html)\n\n<img src=x onerror=bad()>\n[j](javascript:bad())';
    await t.page.evaluate(text => addMessage('assistant', text), structured);
    const body = t.page.locator('.message.assistant .answer-body').last();
    assert.equal(await body.locator('h3').count(), 1);
    assert.equal(await body.locator('ul li').count(), 2);
    assert.equal(await body.locator('table th').count(), 2);
    assert.equal(await body.locator('pre code').count(), 1);
    assert.equal(await body.locator('script, img, a[href^="javascript:"]').count(), 0);
    assert.equal(await body.locator('a[href^="/api/reports/"]').count(), 1);
    const long = '# 核心结论\n\n先调整空调温度。\n\n## 执行步骤\n\n- 先记录用电量\n- 再调整设置\n\n## 详细依据\n\n' + '保留完整解释和计算条件。'.repeat(180) + '\n\n[查看完整报告](/api/reports/by-user/demo/2026/10/plan_demo.html)';
    await t.page.evaluate(text => addMessage('assistant', text, [], ['官方依据'], [{ action: '记录能耗' }]), long);
    const last = t.page.locator('.message.assistant').last();
    assert.equal(await last.locator('.answer-more').count(), 1);
    assert.equal(await last.locator('.answer-more').getAttribute('open'), null);
    assert.equal(await last.locator('.answer-body > p > a[href^="/api/reports/"]').count(), 1);
    assert.equal(await last.locator('.answer-supplement[open]').count(), 0);
    await last.locator('.answer-more summary').click();
    assert.equal(await last.locator('.answer-more').getAttribute('open'), '');
    console.log('PASS: semantic answer headings/list/table, safe escaping, optional details, visible report');
    const artifacts = path.join(root, 'tests', '.artifacts', 'chat-experience');
    fs.mkdirSync(artifacts, { recursive: true });
    await t.page.evaluate(() => {
      startNewConversation();
      document.querySelector('#welcome').classList.add('hidden');
      addMessage('user', '我家有空调和电热水器，先从哪里节电？');
      addMessage('assistant', '**先调整空调和热水器的使用时段。** 这两项不用换设备，适合先做一周观察。\n\n### 今天可以做\n\n1. 空调设在舒适范围，离家前关闭，避免长时间无人运行。\n2. 热水器按实际洗浴时间预约加热，先查看设备说明书是否支持。\n3. 记录调整前后的电表读数，再计算节省的电量。\n\n> 目前缺少设备功率、使用时间和电量记录，暂不估算费用或减排量。\n\n你家的空调每天大约使用多久？');
    });
    for (const [name, width, height] of [['desktop', 1280, 980], ['mobile', 390, 844]]) {
      await t.page.setViewportSize({ width, height });
      await t.page.locator('#chat-container').evaluate(el => el.scrollTop = el.scrollHeight);
      const size = await t.page.evaluate(() => ({ client: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth }));
      assert(size.scroll <= size.client + 1, `no ${name} page overflow: ${JSON.stringify(size)}`);
      await t.page.screenshot({ path: path.join(artifacts, `${name}.png`) });
    }
    assert.deepEqual(t.errors, []);
    console.log('PASS: desktop/mobile layout and no page exceptions');
  } finally { await t.context.close(); await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
