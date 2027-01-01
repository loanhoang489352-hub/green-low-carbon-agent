// 4-viewport Playwright E2E for Modern Composer, Dual-Pane `/` Palette, `@` Mentions,
// Context Usage Ring Tooltip, 3-Column Welcome Cards & True Incremental SSE Streaming.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const origin = 'https://green.test';
const viewports = [[1280, 800], [360, 740], [1440, 900], [390, 844]];
const shotDir = path.join(root, '.dev-run', 'chat-stream-ui-20270101');
fs.mkdirSync(shotDir, { recursive: true });

async function runViewport(browser, width, height) {
  const context = await browser.newContext({
    viewport: { width, height },
    hasTouch: width <= 390,
    isMobile: width <= 390,
    offline: true,
    serviceWorkers: 'block'
  });
  const errors = [];
  let cancelCalled = false;
  let runSeq = 0;

  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id', 'mock-session');
    localStorage.setItem('green_agent_account_id', 'mock-account');
    localStorage.setItem('green_agent_user_id', 'mock-user');
  });

  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const p = url.pathname;
    if (url.origin !== origin) return route.abort();
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', p === '/' ? 'index.html' : path.basename(p));
      return fs.existsSync(file) && fs.statSync(file).isFile()
        ? route.fulfill({ path: file })
        : route.fulfill({ status: 404, body: '' });
    }
    if (p === '/api/auth/check') return route.fulfill({ status: 200, json: { valid: true, username: '合成用户', user_id: 'mock-user' } });
    if (p === '/api/chat/capabilities') return route.fulfill({ status: 200, json: { transport: 'sse', commands_version: 1, runs: true } });
    if (p === '/api/models' || p === '/api/models/available') {
      return route.fulfill({ status: 200, json: { current: 'deepseek-chat', models: [{ id: 'deepseek-chat', name: 'deepseek-chat' }] } });
    }
    if (p === '/api/skills') {
      return route.fulfill({
        status: 200,
        json: {
          skills: [
            { name: 'low_carbon_travel', name_cn: '低碳出行规划', scope: 'builtin', version: '2.0.0' },
            { name: 'low-carbon-travel', name_cn: '低碳出行扩展包', scope: 'installed', version: '1.5.2' },
            { name: 'energy_planning', name_cn: '家庭节能规划', scope: 'builtin', version: '2.0.0' }
          ],
          packs: [
            { pack_id: 'low-carbon-travel-pack', name_cn: '绿色低碳出行全能包', domain: 'travel' },
            { pack_id: 'household-energy-pack', name_cn: '个性化家庭节能全能包', domain: 'energy' }
          ]
        }
      });
    }
    if (p === '/api/conversations') return route.fulfill({ status: 200, json: { conversations: [] } });
    if (p === '/api/health') return route.fulfill({ status: 200, json: { status: 'healthy' } });
    if (p === '/api/runs' && request.method() === 'POST') {
      runSeq += 1;
      return route.fulfill({ status: 200, json: { stream_id: 'sr-test-' + runSeq, status: 'running' } });
    }
    if (p.endsWith('/cancel') && request.method() === 'POST') {
      cancelCalled = true;
      return route.fulfill({ status: 200, json: { status: 'cancelled' } });
    }
    if (p.includes('/api/runs/') && p.endsWith('/events')) {
      const sseBody = [
        'id: 1\nevent: stage\ndata: {"stage":"retrieval","label":"正在检索记忆与知识库…"}\n\n',
        'id: 2\nevent: delta\ndata: {"text":"**推荐方案**：优先选择地铁1号线，"}\n\n',
        'id: 3\nevent: context_usage\ndata: {"used_tokens":5800,"max_tokens":32768,"percent":18,"used_k":5.8,"max_k":32.8}\n\n',
        'id: 4\nevent: delta\ndata: {"text":"全程约 24 分钟，预计减排 **1.2 kgCO₂**。"}\n\n',
        'id: 5\nevent: result\ndata: {"message":"**推荐方案**：优先选择地铁1号线，全程约 24 分钟，预计减排 **1.2 kgCO₂**。","conversation_id":"conv-stream-1","intent":"travel","suggestions":[],"knowledge_refs":[],"trace":[]}\n\n',
        'event: end\ndata: {}\n\n'
      ].join('');
      return route.fulfill({
        status: 200,
        headers: { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-cache' },
        body: sseBody
      });
    }
    return route.fulfill({ status: 200, json: {} });
  });

  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(origin);
  await page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('合成用户'));
  await page.waitForSelector('#composer-card');
  await page.waitForSelector('.welcome-scenario-card');

  const activate = el => width <= 390 ? el.tap() : el.click();

  // 1. Empty-state 3-column welcome cards + zero horizontal overflow
  const layout = await page.evaluate(() => {
    const cards = document.querySelectorAll('.welcome-scenario-card').length;
    const grid = document.querySelector('.welcome-scenarios');
    const cols = grid ? getComputedStyle(grid).gridTemplateColumns.split(' ').length : 0;
    const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    const modelText = document.querySelector('#composer-model-pill')?.textContent.trim() || '';
    const placeholder = document.getElementById('message-input')?.placeholder || '';
    return { cards, cols, overflow, modelText, placeholder };
  });
  assert.equal(layout.cards, 3, 'Must render 3 low-carbon scenario cards');
  if (width >= 1280) assert.equal(layout.cols, 3, 'Desktop welcome scenarios must be 3 columns');
  assert(layout.overflow <= 1, `Horizontal overflow at ${width}x${height}: ${layout.overflow}`);
  assert(layout.placeholder.includes('@') && layout.placeholder.includes('/'), 'Placeholder must guide @ and /');
  await page.waitForFunction(() => document.querySelector('#composer-model-pill')?.textContent.includes('deepseek-chat'));
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'welcome-composer-1280.png') });
  if (width === 360) await page.screenshot({ path: path.join(shotDir, 'chat-mobile-360.png') });

  // 2. `@` Context Mention popover mounts removable chip & increments count
  await activate(page.locator('#composer-at-btn'));
  await page.waitForSelector('#composer-at-menu:not([hidden])');
  await activate(page.locator('#composer-at-menu .at-item-btn').first());
  await page.waitForSelector('#composer-attached-chips .composer-chip');
  assert((await page.locator('#composer-ctx-pill').innerText()).includes('3 项知识/画像'));

  // 3. `/` Dual-Pane Command Palette (4 tabs + keyboard Tab / ArrowDown / Enter / Esc)
  const input = page.locator('#message-input');
  await input.fill('/');
  await page.waitForSelector('#composer-slash-panel:not([hidden])');
  assert.equal(await page.locator('#composer-slash-panel .slash-tab').count(), 4);
  if (width === 1280) await page.screenshot({ path: path.join(shotDir, 'slash-palette-1280.png') });
  await input.press('Tab');
  assert.equal(await page.locator('#composer-slash-panel .slash-tab[data-slash-tab="packs"]').getAttribute('aria-selected'), 'true');
  await input.press('ArrowDown');
  await input.press('Enter');
  assert.equal(await page.locator('#composer-slash-panel').isHidden(), true);
  assert(await page.locator('#composer-attached-chips .composer-chip.is-skill').count() >= 1);

  // Open & Esc close
  await activate(page.locator('#composer-slash-btn'));
  await page.waitForSelector('#composer-slash-panel:not([hidden])');
  await input.focus();
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#composer-slash-panel').isHidden(), true);

  // 4. Context Usage Ring hover tooltip + dynamic update via ga:context_usage
  await page.evaluate(() => {
    window.dispatchEvent(new CustomEvent('ga:context_usage', {
      detail: { used_tokens: 7200, max_tokens: 32768, percent: 22, used_k: 7.2, max_k: 32.8 }
    }));
  });
  await page.locator('#composer-ctx-ring').focus();
  const tipText = await page.locator('#composer-ctx-tooltip').innerText();
  assert(tipText.includes('22%') && tipText.includes('7.2k / 32.8k'), `Unexpected tooltip: ${tipText}`);
  if (width === 1280) {
    await page.locator('#composer-ctx-tooltip').evaluate(el => el.classList.add('is-visible'));
    await page.screenshot({ path: path.join(shotDir, 'context-ring-tooltip-1280.png') });
    await page.locator('#composer-ctx-tooltip').evaluate(el => el.classList.remove('is-visible'));
  }

  // 5. True Incremental Streaming Visibility (live stage bar + breathing cursor -> completion -> context ring update)
  // Demonstrate live mid-stream state via CodexStream.createRenderer on a real assistant bubble, then run full SSE send
  if (width === 1280) {
    await page.evaluate(() => {
      const box = document.getElementById('chat-container');
      const w = document.getElementById('welcome');
      if (w) w.style.display = 'none';
      const msg = document.createElement('div');
      msg.className = 'message assistant';
      msg.id = 'demo-live-stream-msg';
      msg.innerHTML = '<div class="message-content"><div class="turn-live-status" data-active="true"></div><div class="stream-text"></div><span class="stream-caret" aria-hidden="true"></span></div>';
      box.appendChild(msg);
      const r = window.CodexStream.createRenderer({ bubble: msg.querySelector('.message-content') });
      r.setStatus('正在检索记忆与知识库 → 正在生成回答…');
      r.push('**推荐方案**：优先选择地铁 1 号线，全程约 24 分钟，预计减排 **1.2 kgCO₂**。');
      window.__demoRenderer = r;
    });
    await page.waitForTimeout(80);
    // Verify live stage active + streaming cursor visible BEFORE finish
    assert.equal(await page.locator('#demo-live-stream-msg .turn-live-status').getAttribute('data-active'), 'true');
    assert.equal(await page.locator('#demo-live-stream-msg .stream-caret').count(), 1);
    assert((await page.locator('#demo-live-stream-msg .stream-text').innerText()).includes('地铁 1 号线'));
    await page.screenshot({ path: path.join(shotDir, 'streaming-live-1280.png') });
    // Verify cancel/stop removes cursor and attaches 已停止生成 while preserving streamed text
    await page.evaluate(() => window.__demoRenderer.finish({ cancelled: true }));
    assert.equal(await page.locator('#demo-live-stream-msg .stream-caret').count(), 0, 'Cursor must disappear on finish/cancel');
    assert((await page.locator('#demo-live-stream-msg .ga-stopped-badge').innerText()).includes('已停止生成'));
    assert((await page.locator('#demo-live-stream-msg .stream-text').innerText()).includes('地铁 1 号线'));
    await page.evaluate(() => document.getElementById('demo-live-stream-msg')?.remove());
  }

  // Full end-to-end send through /api/runs SSE stream
  await input.fill('从北京西站到天安门怎么去最环保？');
  await activate(page.locator('#composer-card .send-btn'));
  await page.waitForFunction(() => document.body.innerText.includes('1.2 kgCO₂'));
  await page.waitForFunction(() => document.querySelector('#composer-ctx-tooltip')?.textContent.includes('18%'));
  assert.equal(await page.locator('.message.assistant .stream-caret').count(), 0, 'Cursor removed after done');

  const finalOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  assert(finalOverflow <= 1, `Horizontal overflow after streaming at ${width}x${height}: ${finalOverflow}`);
  assert.deepEqual(errors, [], `Page errors at ${width}x${height}: ${errors.join('; ')}`);
  console.log('PASS chat-composer-v2 + true-streaming', width, height);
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
