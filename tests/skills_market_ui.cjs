const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '..');

// 合成账号/目录/运行记录:不碰真实账号、真实 provider 或真实数据。
const SKILLS = [
  { scope: 'builtin', name: 'low_carbon_travel', name_cn: '低碳出行规划', version: '2.0.0',
    description: '结合实时定位、城市消歧与天气生成真实多方式路线。', category: 'travel',
    when_to_use: '出行 / 通勤 / 路线', tools: ['travel_planning'], permissions: [],
    installed: true, enabled: true, installable: false, status: 'active' },
  { scope: 'installed', name: 'energy_planner', name_cn: '家庭节能规划', version: '1.2.0',
    description: '按家庭人口与面积给出节水/节电/节气方案。', category: 'energy',
    when_to_use: '节能 / 电费 / 水费', tools: [], permissions: ['network:outbound'],
    installed: true, enabled: true, installable: false, status: 'installed',
    source: 'local:skills/energy_planner', checksum: 'abc123', author: 'green-agent' },
  { scope: 'local', name: 'carbon_report', name_cn: '碳报告生成', version: '0.9.0',
    description: '把行为数据整理成可分享的减排报告。', category: 'report',
    when_to_use: '报告 / 分享', tools: [], permissions: [], installable: true,
    source: 'local:skills/carbon_report', status: 'available' },
];
// 让目录长于视口:滚动测试必须真的溢出
for (let i = 0; i < 24; i++) {
  SKILLS.push({
    scope: 'local', name: `filler_${i}`, name_cn: `填充技能 ${i}`, version: '1.0.0',
    description: '用于把技能市场列表撑长,验证可以滚动。', category: 'general',
    when_to_use: '测试', tools: [], permissions: [], installable: true,
    source: `local:skills/filler_${i}`, status: 'available'
  });
}

async function fixture(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 760 } });
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'test-token');
    localStorage.setItem('green_agent_account_id', 'test-account');
    localStorage.setItem('green_agent_user_id', 'test-user');
  });
  const page = await context.newPage();
  const errors = [], calls = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== 'https://green.test') return route.abort();
    const p = url.pathname;
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    let data = {}, status = 200;
    if (p === '/api/auth/check') data = { valid: true, username: '测试用户', user_id: 'test-user' };
    else if (p === '/api/chat/capabilities') data = { transport: 'polling', commands_version: 1, runs: true };
    else if (p === '/api/skills') data = { skills: SKILLS, count: SKILLS.length, scopes: ['builtin', 'local', 'installed'] };
    else if (p === '/api/runs') {
      calls.push(request.postDataJSON());
      // P17 门禁:账号没配自己的 key → 结构化 403(错误信封是 {ok:false,error:{message}})
      status = 403;
      data = { ok: false, error: { code: 'FORBIDDEN', status: 403, reason_code: 'LLM_KEY_REQUIRED',
        message: '请先在「设置」里配置你自己的 LLM API key —— 本服务各账号使用各自 key,不共享服务端 token。' } };
    } else if (p === '/api/health') data = { status: 'healthy' };
    else if (p === '/api/models' || p === '/api/models/available') data = { models: [] };
    return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
  });
  await page.goto('https://green.test/');
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('测试用户'));
  return { context, page, errors, calls };
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const t = await fixture(browser);
  try {
    const imageDir = path.join(root, 'tests', '.artifacts', 'market-redesign');
    fs.mkdirSync(imageDir, { recursive: true });
    for (const [width, height, name] of [[1440, 900, 'welcome-desktop'], [390, 844, 'welcome-mobile']]) {
      await t.page.setViewportSize({ width, height });
      await t.page.screenshot({ path: path.join(imageDir, name + '.png') });
    }
    await t.page.setViewportSize({ width: 1280, height: 760 });
    // ---------- ① 技能市场能打开并渲染 ----------
    await t.page.locator('.tab[data-tab="skills"]').click();
    await t.page.waitForSelector('#skill-grid .skill-card');
    const cardCount = await t.page.locator('#skill-grid .skill-card').count();
    assert.equal(cardCount, SKILLS.length, '目录卡片数量');
    assert.equal(await t.page.locator('#skill-count').innerText(), String(SKILLS.length));
    await t.page.locator('#skill-categories button[data-category="travel"]').click();
    assert.equal(await t.page.locator('#skill-grid .skill-card').count(), 1, '领域筛选');
    assert.equal(await t.page.locator('#skill-count').innerText(), '1');
    await t.page.locator('#skill-categories button[data-category="all"]').click();
    assert.equal(await t.page.locator('#skill-grid .skill-card').count(), SKILLS.length);
    for (const [width, height, name] of [[1440, 900, 'desktop'], [390, 844, 'mobile'], [360, 760, 'narrow']]) {
      await t.page.setViewportSize({ width, height });
      await t.page.evaluate(() => { document.getElementById('skills-tab').scrollTop = 0; });
      const geometry = await t.page.evaluate(() => ({
        document: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        market: document.getElementById('skills-tab').scrollWidth - document.getElementById('skills-tab').clientWidth
      }));
      assert(geometry.document <= 1 && geometry.market <= 1, `${name} horizontal overflow: ${JSON.stringify(geometry)}`);
      await t.page.screenshot({ path: path.join(imageDir, name + '.png') });
    }
    await t.page.setViewportSize({ width: 1280, height: 760 });
    console.log('PASS: 技能市场标签页打开并渲染卡片');

    // ---------- ② 能滚动(列表不被裁掉) ----------
    const scroll = await t.page.evaluate(() => {
      const panel = document.getElementById('skills-tab');
      const before = panel.scrollTop;
      panel.scrollTop = 400;
      return {
        scrollHeight: panel.scrollHeight, clientHeight: panel.clientHeight,
        before, after: panel.scrollTop,
        overflowY: getComputedStyle(panel).overflowY
      };
    });
    assert(scroll.scrollHeight > scroll.clientHeight, `列表应当溢出容器: ${JSON.stringify(scroll)}`);
    assert(scroll.after > scroll.before, `应当真的能滚动: ${JSON.stringify(scroll)}`);
    assert.equal(scroll.overflowY, 'auto');
    console.log('PASS: 技能市场列表可以滚动', JSON.stringify(scroll));

    // ---------- ③ 点卡片能看详情 ----------
    await t.page.locator('#skill-grid .skill-card').first().click();
    await t.page.waitForSelector('#skill-detail-overlay');
    const detailText = await t.page.locator('#skill-detail-overlay').innerText();
    assert(detailText.includes('低碳出行规划'), '详情里要有技能名');
    assert(detailText.includes('travel_planning'), '详情里要列出依赖工具');
    await t.page.locator('#skill-detail-overlay button[data-role="close"]').click();
    assert.equal(await t.page.locator('#skill-detail-overlay').count(), 0);
    console.log('PASS: 点击卡片打开详情并可关闭');

    // ---------- ④ 详情按钮同样可用 ----------
    await t.page.locator('#skill-grid .skill-card').nth(2).locator('button[data-action="detail"]').click();
    await t.page.waitForSelector('#skill-detail-overlay');
    assert((await t.page.locator('#skill-detail-overlay').innerText()).includes('碳报告生成'));
    await t.page.keyboard.press('Escape');
    assert.equal(await t.page.locator('#skill-detail-overlay').count(), 0, 'Escape 应关闭详情');
    await t.page.locator('#skill-grid .skill-card').nth(2).locator('button[data-action="detail"]').click();
    await t.page.waitForSelector('#skill-detail-overlay');
    await t.page.locator('#skill-detail-overlay').click({ position: { x: 5, y: 5 } });
    assert.equal(await t.page.locator('#skill-detail-overlay').count(), 0, '遮罩应关闭详情');
    console.log('PASS: 详情按钮可用');

    // ---------- ⑤ 403 不能渲染成 [object Object] ----------
    await t.page.locator('.tab[data-tab="chat"]').click();
    await t.page.locator('#message-input').fill('北京到上海怎么走');
    await t.page.locator('.send-btn').click();
    await t.page.waitForFunction(() => !_isSending);
    const bubble = await t.page.locator('#chat-container .message.assistant').last().innerText();
    assert(!bubble.includes('[object Object]'), `错误消息不能是对象字符串: ${bubble}`);
    assert(bubble.includes('API key'), `应当显示服务端给的原因: ${bubble}`);
    const retryLabel = await t.page.locator('#chat-container .message.assistant').last()
      .locator('.retry-btn').innerText();
    assert(retryLabel.includes('API Key'), `应当给出可操作入口: ${retryLabel}`);
    console.log('PASS: 结构化 403 显示真实原因并给出配置入口:', bubble.replace(/\n/g, ' ').slice(0, 60));

    assert.deepEqual(t.errors, []);
    console.log('PASS: 技能市场 UI(滚动/点击/详情)与错误文案');
  } finally { await t.context.close(); await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });

// ---------- 服务端缓存丢失时的自愈 ----------
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 760 } });
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'test-token');
    localStorage.setItem('green_agent_account_id', 'test-account');
    localStorage.setItem('green_agent_user_id', 'test-user');
    localStorage.setItem('api_key', 'sk-local-cached-key');
    localStorage.setItem('api_key_owner', 'test-user');
    localStorage.setItem('api_provider', 'deepseek');
  });
  const page = await context.newPage();
  const errors = [], keySaves = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin !== 'https://green.test') return route.abort();
    const p = url.pathname;
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    let data = {}, status = 200;
    if (p === '/api/auth/check') data = { valid: true, username: '测试用户', user_id: 'test-user' };
    else if (p === '/api/chat/capabilities') data = { transport: 'polling', commands_version: 1, runs: true };
    else if (p === '/api/settings/model') data = { has_key: false, provider: null, model: null };
    else if (p === '/api/settings/api-key') {
      keySaves.push(request.postDataJSON());
      data = { status: 'saved', has_key: true };
    } else if (p === '/api/runs') {
      // 第一次没有 key → 403;补回之后应当成功
      if (keySaves.length === 0) {
        status = 403;
        data = { ok: false, error: { code: 'FORBIDDEN', status: 403, reason_code: 'LLM_KEY_REQUIRED',
          message: '请先在「设置」里配置你自己的 LLM API key —— 本服务各账号使用各自 key,不共享服务端 token。' } };
      } else {
        status = 202;
        data = { stream_id: 'sr_test', status: 'running', cursor: 0, reused: false };
      }
    } else if (p === '/api/runs/sr_test/events') {
      data = {
        stream_id: 'sr_test', status: 'done', phase: '完成', cursor: 2,
        events: [{ seq: 1, ts: 1, type: 'delta', data: { text: '北京到上海建议坐高铁。' } },
                 { seq: 2, ts: 2, type: 'result', data: { message: '北京到上海建议坐高铁。' } }],
        result: { message: '北京到上海建议坐高铁。', conversation_id: 'c1', suggestions: [], knowledge_refs: [] },
        error: null, partial_text: '北京到上海建议坐高铁。', can_continue: false
      };
    } else if (p === '/api/health') data = { status: 'healthy' };
    else if (p === '/api/models' || p === '/api/models/available') data = { models: [] };
    return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
  });
  await page.goto('https://green.test/');
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('测试用户'));
  try {
    // 登录后的自愈:服务端没有 key,本机有 → 应自动补传
    await page.waitForTimeout(900);
    assert(keySaves.length >= 1, '登录后应自动用本机 key 补回服务端');
    assert.equal(keySaves[0].api_key, 'sk-local-cached-key');
    console.log('PASS: 服务端 key 丢失时,登录后自动用本机留存的那份补回');

    // 补回之后聊天不再 403
    await page.locator('#message-input').fill('北京到上海怎么走');
    await page.locator('.send-btn').click();
    await page.waitForFunction(() => !_isSending);
    const bubble = await page.locator('#chat-container .message.assistant').last().innerText();
    assert(!bubble.includes('API key'), `补回后不该再提示缺 key: ${bubble}`);
    console.log('PASS: 补回 key 后本轮可正常发起');
    assert.deepEqual(errors, []);
  } finally { await context.close(); await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
