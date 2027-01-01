// 4-viewport Playwright E2E verifying all 5 real-world fixes & screenshots (2027-01-01).
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const origin = 'https://green.test';
const viewports = [[1280, 800], [360, 740], [1440, 900], [390, 844]];
const shotDir = path.join(root, '.dev-run', 'opt-verify-20270101');
fs.mkdirSync(shotDir, { recursive: true });

function buildSyntheticTravelReportHtml() {
  const tpl = fs.readFileSync(path.join(root, 'src', 'agent', 'templates', 'travel_plan_report.html'), 'utf8');
  // Render minimal clean HTML using the real CSS + 2-column structure from travel_plan_report.html
  const styleMatch = tpl.match(/<style>[\s\S]*?<\/style>/);
  const styleTag = styleMatch ? styleMatch[0] : '';
  return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">${styleTag}</head><body>
  <header><b>绿色出行 / 交互式行程单</b><span>2027-01-01 生成</span></header>
  <main>
    <section class="ticket"><h1>杭州 2 日低碳出行方案</h1><div class="metrics"><b>总减排 6.4 kgCO₂</b><b>预估 ¥86</b></div></section>
    <div class="grid">
      <div class="report-col-main">
        <section class="stack" id="arrival"><div class="head"><h2>先到目的地</h2><small>单程</small></div><p>上海虹桥站 → 杭州东站 · 高铁 45 分钟</p></section>
        <section class="stack" id="compare"><div class="head"><h2>每天怎么走</h2><small>3 个方案</small></div>
          <article class="route-row"><div class="route-title">1 · 地铁 + 步行 <span class="pill">原方案</span></div><p>地铁 1 号线直达西湖景区，步行 600 米。</p></article>
          <article class="route-row"><div class="route-title">2 · 公交专线</div><p>游 2 路低碳纯电公交，全程 32 分钟。</p></article>
          <article class="route-row"><div class="route-title">3 · 公共自行车</div><p>沿北山街绿道骑行 4.2 公里，零排放。</p></article>
        </section>
      </div>
      <div class="report-col-side">
        <section class="stack" id="actions"><div class="head"><h2>出发准备</h2><span class="pill">准备</span></div>
          <dl class="hint"><dt>如果</dt><dd>明天早 8 点出发</dd><dt>就</dt><dd>优先乘地铁 1 号线</dd><dt>备选</dt><dd>下雨改乘纯电公交</dd></dl>
          <button class="primary" type="button">导出单次日历提醒 (.ics)</button>
        </section>
      </div>
    </div>
  </main></body></html>`;
}

async function runViewport(browser, width, height) {
  const context = await browser.newContext({
    viewport: { width, height },
    hasTouch: width <= 390,
    isMobile: width <= 390,
    offline: true,
    serviceWorkers: 'block'
  });
  const errors = [];
  let lastRunPayload = null;
  let extEnabled = false;

  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'mock-session');
    localStorage.setItem('green_agent_account_id', 'mock-account');
    localStorage.setItem('green_agent_user_id', 'mock-user');
    localStorage.setItem('green_agent_locale', 'zh');
  });

  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const p = url.pathname;
    if (url.origin !== origin) return route.abort();
    if (p === '/synthetic-report.html') {
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: buildSyntheticTravelReportHtml() });
    }
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) && fs.statSync(file).isFile()
        ? route.fulfill({ path: file })
        : route.fulfill({ status: 404, body: '' });
    }
    if (p === '/api/auth/check') return route.fulfill({ status: 200, json: { valid: true, username: '合成用户', user_id: 'mock-user' } });
    if (p === '/api/chat/capabilities') return route.fulfill({ status: 200, json: { transport: 'sse', commands_version: 1, runs: true } });
    if (p === '/api/models' || p === '/api/models/available') return route.fulfill({ status: 200, json: { current: 'deepseek-chat', models: [{ id: 'deepseek-chat' }] } });
    if (p === '/api/skills') {
      return route.fulfill({
        status: 200,
        json: {
          skills: [
            {
              entry_id: 'skill-travel-ext', scope: 'installed', name: 'low-carbon-travel', name_cn: '低碳出行规划',
              version: '1.5.2', description: '统一低碳出行规划技能（由内置引擎托管）', category: 'travel',
              tools: ['travel_planning'], permissions: [], gate: 'approved', execution_mode: 'executable',
              installed: true, enabled: extEnabled, effective_active: extEnabled, status: 'installed'
            },
            {
              entry_id: 'skill-travel-builtin', scope: 'builtin', name: 'low_carbon_travel', name_cn: '低碳出行规划（内置）',
              version: '2.0.0', description: '宿主内置低碳出行引擎', category: 'travel',
              tools: ['travel_planning'], permissions: [], gate: 'approved', execution_mode: 'executable',
              installed: true, enabled: true, effective_active: true, status: 'active'
            }
          ],
          packs: []
        }
      });
    }
    if (p === '/api/skills/toggle') {
      const b = JSON.parse(request.postData() || '{}');
      extEnabled = Boolean(b.enabled);
      return route.fulfill({
        status: 200,
        json: { name: 'low-carbon-travel', enabled: extEnabled, effective_active: extEnabled, admission_status: 'approved', applied: { status: 'loaded', effective_active: extEnabled, host_first_shadowed: false } }
      });
    }
    if (p === '/api/skills/user/create' && request.method() === 'POST') {
      const b = JSON.parse(request.postData() || '{}');
      return route.fulfill({ status: 200, json: { skill: { name: b.slug, name_cn: b.name_cn, user_owned: true, scope: 'user' } } });
    }
    if (p === '/api/packs/user/create' && request.method() === 'POST') {
      const b = JSON.parse(request.postData() || '{}');
      return route.fulfill({ status: 200, json: { pack: { pack_id: b.pack_id, name_cn: b.name_cn, user_owned: true } } });
    }
    if (p === '/api/runs' && request.method() === 'POST') {
      lastRunPayload = JSON.parse(request.postData() || '{}');
      return route.fulfill({ status: 200, json: { stream_id: 'sr-opt-1', status: 'running' } });
    }
    if (p.includes('/api/runs/') && p.endsWith('/events')) {
      return route.fulfill({
        status: 200,
        headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
        body: 'id: 1\nevent: delta\ndata: {"text":"Green transit plan ready."}\n\nid: 2\nevent: result\ndata: {"message":"Green transit plan ready.","conversation_id":"c1","intent":"travel","trace":[]}\n\nevent: end\ndata: {}\n\n'
      });
    }
    return route.fulfill({ status: 200, json: {} });
  });

  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  page.on('pageerror', e => errors.push(e.message));

  // 1. HTML Travel Report zero-blank-gap verification
  await page.goto(origin + '/synthetic-report.html');
  const gap = await page.evaluate(() => {
    const a = document.getElementById('arrival').getBoundingClientRect();
    const c = document.getElementById('compare').getBoundingClientRect();
    return Math.round(c.top - a.bottom);
  });
  assert(gap <= 24, `Travel report blank gap too large: ${gap}px`);
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'travel-report-no-gap-1280.png'), fullPage: true });

  // Load main app
  await page.goto(origin);
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('合成用户'));
  await page.waitForSelector('#composer-card');
  const activate = el => width <= 390 ? el.tap() : el.click();

  // 2. Interactive `N 项知识/画像` drawer (toggle checkboxes, count ±1, Turn Off All, Done, Esc)
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('2 项知识/画像'));
  await activate(page.locator('#composer-ctx-pill'));
  await page.waitForSelector('#composer-ctx-drawer:not([hidden])');
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'ctx-drawer-1280.png') });
  await page.locator('#composer-ctx-drawer input[data-ctx-src="kb_carbon"]').check();
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('3 项知识/画像'));
  await activate(page.locator('#composer-ctx-drawer [data-action="ctx-disable-all"]'));
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('0 项知识/画像'));
  await page.locator('#composer-ctx-drawer input[data-ctx-src="kb_policy"]').check();
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('1 项知识/画像'));
  await activate(page.locator('#composer-ctx-drawer [data-action="ctx-done"]'));
  assert.equal(await page.locator('#composer-ctx-drawer').isHidden(), true);

  // 3. Real Bilingual Switching via #lang-switcher-select (zh -> en) & payload propagation
  await page.locator('#header-more summary').click();
  await page.locator('#lang-switcher-select').selectOption('en');
  await page.waitForFunction(() => document.querySelector('.tab[data-tab="skills"]')?.textContent.includes('Skill Market'));
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('1 Knowledge/Profile'));
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'bilingual-en-1280.png') });
  // Send message to verify locale + context_sources sent to /api/runs
  await page.locator('#message-input').fill('Green route to West Lake');
  await activate(page.locator('#composer-card .send-btn'));
  await page.waitForFunction(() => document.body.innerText.includes('Green transit plan ready.'));
  assert.equal(lastRunPayload.locale, 'en');
  assert.deepEqual(lastRunPayload.context_sources, ['kb_policy']);
  await page.evaluate(() => { document.getElementById('header-more').open = true; });
  await page.locator('#lang-switcher-select').selectOption('zh');
  await page.evaluate(() => { document.getElementById('header-more').open = false; });

  // 4. Structured Execution Trace v2 (Pack -> Step -> Market Skill Badges -> Harness / Loop / RSI)
  if (width === 1280) {
    await page.evaluate(() => {
      const box = document.getElementById('chat-container');
      const msg = document.createElement('div');
      msg.className = 'message assistant';
      msg.id = 'demo-trace-v2-msg';
      msg.innerHTML = '<div class="message-content"><p>已为您规划杭州 2 日低碳出行方案。</p></div>';
      box.appendChild(msg);
      window.ChatComposerV2.renderStructuredTrace(msg.querySelector('.message-content'), {
        pack_id: 'low-carbon-travel-pack',
        pack_name: '绿色低碳出行全能包',
        harness_summary: { passed: 3, total: 3 },
        loop_summary: { attempts: 2, max_loops: 2, repaired: true },
        steps: [
          { step: 1, step_name: '需求澄清与约束锁定', skills: [{ slug: 'low-carbon-travel', label: '低碳出行规划' }, { slug: 'profile-mining', label: '画像提取' }], harness_checks: [], loop: { attempts: 1, max_loops: 2, note: '单轮直通' } },
          { step: 2, step_name: '站点与实况路线核验', skills: [{ slug: 'low-carbon-travel', label: '低碳出行规划' }], harness_checks: [], loop: { attempts: 1, max_loops: 2, note: '单轮直通' } },
          { step: 3, step_name: '碳排核算与四维排序', skills: [{ slug: 'carbon-accounting', label: '碳排核算' }, { slug: 'policy-query', label: '双碳政策检索' }], harness_checks: [{ name: '真实数据源校验', passed: true }, { name: '碳排口径一致', passed: true }, { name: '无虚构坐标', passed: true }], loop: { attempts: 2, max_loops: 2, note: 'Loop 第 2 次自愈校验通过' } },
          { step: 4, step_name: '报告交付与行为复盘', skills: [{ slug: 'daily-behavior-coaching', label: '日常行为教练' }], harness_checks: [], loop: { attempts: 1, max_loops: 2, note: '单轮直通' }, rsi: { summary: '复用 1 条已验证活跃经验' } }
        ]
      });
    });
    await page.waitForSelector('#demo-trace-v2-msg .ga-trace-v2');
    assert.equal(await page.locator('#demo-trace-v2-msg .ga-tv2-step').count(), 4);
    assert(await page.locator('#demo-trace-v2-msg .ga-tv2-skill-btn[data-open-skill="low-carbon-travel"]').count() >= 1);
    await page.screenshot({ path: path.join(shotDir, 'structured-trace-v2-1280.png') });
  }

  // 5. Skill Market: SINGLE "低碳出行规划" card & clean enable without host_first_shadowed!
  await page.locator('.tab[data-tab="skills"]').evaluate(el => el.click());
  await page.waitForSelector('#skill-grid .skill-card');
  const travelCardsCount = await page.locator('#skill-grid .skill-card').count();
  assert.equal(travelCardsCount, 1, `Expected 1 unified travel skill card in market, got ${travelCardsCount}`);
  await activate(page.locator('#skill-grid .skill-card button[data-action="toggle"]'));
  await page.waitForFunction(() => document.querySelector('#skill-grid .skill-card')?.innerText.includes('已启用'));
  assert.equal(await page.locator('#skill-grid .skill-card-faulty').count(), 0, 'Must not show host_first_shadowed error');
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'market-single-travel-1280.png') });

  // 6. `+ 新建技能` (.zip upload entry) + Fullscreen toggle (100vw x 100vh) & `+ 新建技能包` modal
  await activate(page.locator('#skill-create-btn'));
  await page.waitForSelector('#us-zip');
  const fsBtn = page.locator('#skill-detail-overlay [data-role="toggle-fullscreen"]');
  assert.equal(await fsBtn.getAttribute('aria-pressed'), 'false');
  await activate(fsBtn);
  assert.equal(await fsBtn.getAttribute('aria-pressed'), 'true');
  const fsBox = await page.locator('#skill-detail-overlay .sm-detail-modal').boundingBox();
  assert(fsBox.width >= width - 2 && fsBox.height >= height - 2, `Fullscreen modal must fill viewport: ${JSON.stringify(fsBox)}`);
  await activate(fsBtn);
  assert.equal(await fsBtn.getAttribute('aria-pressed'), 'false');
  await page.locator('#us-name').fill('校园骑行助手');
  await page.locator('#us-slug').fill('campus-bike');
  await activate(page.locator('#us-submit'));
  await page.waitForFunction(() => !document.getElementById('skill-detail-overlay'));

  await activate(page.locator('#pack-create-btn'));
  await page.waitForSelector('#up-clone');
  await page.locator('#up-name').fill('个人出游包');
  await page.locator('#up-id').fill('my-travel-pack');
  await activate(page.locator('#up-submit'));
  await page.waitForFunction(() => !document.getElementById('skill-detail-overlay'));

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(overflow <= 1, `Horizontal overflow at ${width}x${height}: ${overflow}`);
  assert.deepEqual(errors, [], `Page errors at ${width}x${height}: ${errors.join('; ')}`);
  console.log('PASS opt-verify-20270101', width, height);
  await context.close();
}

(async () => {
  const browser = await chromium.launch({ channel: process.env.MARKET_TEST_BROWSER || 'chrome', headless: true });
  try {
    for (const [w, h] of viewports) await runViewport(browser, w, h);
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
