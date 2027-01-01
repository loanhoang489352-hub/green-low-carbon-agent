const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const outDir = path.join(root, '.dev-run', 'codex-stream-ui-20261217');
fs.mkdirSync(outDir, { recursive: true });

const STREAM_CHUNKS = [
  '### 今晚可先执行的低摩擦节能方案\n\n',
  '根据你家 **3人北京家庭** 的设备配置，先从零舒适损失的两步开始：\n\n',
  '1. **热水器预约加热**：避开晚间持续保温，先坚持一周观察电表。\n',
  '2. **空调滤网清洁与设定**：保持舒适区间，离家前顺手关闭。\n\n',
  '```yaml\nplan_mode: utility_v2\npriority: money\ntariff_tier1: 0.4883\n```\n\n',
  '> 以上为合成情景演示；实际节电仍以家庭计量记录为准。'
];
const FULL_MESSAGE = STREAM_CHUNKS.join('');

const PERSONALIZATION = {
  behavior_scaffold: {
    stage: '准备',
    function_code: 'if_then_action_plan',
    if_then_plan: {
      cue: '今晚洗漱前查看电热水器定时键',
      action: '将加热时段设为 20:30–22:00，其余时间自动待机',
      fallback: '若家人临时晚归，可单次一键速热而不改动长期预约'
    }
  }
};

function startFixtureServer() {
  const pollDelays = [];
  let lastPollTs = 0;
  let pollStep = 0;
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    const p = url.pathname;
    if (p === '/api/auth/check') return json({ valid: true, user_id: 'synthetic-u1', username: '合成测试' });
    if (p === '/api/chat/capabilities') return json({ transport: 'polling', runs: true, commands_version: 1 });
    if (p === '/api/models' || p === '/api/models/available') return json({ models: [] });
    if (p === '/api/health') return json({ ok: true, status: 'ok' });
    if (p === '/api/runs' && req.method === 'POST') {
      pollStep = 0;
      lastPollTs = 0;
      return json({ stream_id: 'sr_codex_demo', status: 'running', cursor: 0 }, 202);
    }
    if (p === '/api/runs/sr_codex_demo/events') {
      const now = Date.now();
      if (lastPollTs > 0) pollDelays.push(now - lastPollTs);
      lastPollTs = now;
      pollStep++;
      if (pollStep === 1) {
        return json({
          status: 'running',
          phase: '检索知识库与家庭画像',
          cursor: 2,
          events: [
            { seq: 1, type: 'status', data: { id: 1, step: 'profile', label: '核对四元作用域信念账本', status: 'done', duration_ms: 1120, detail: { summary: '已确认省钱优先目标' } } },
            { seq: 2, type: 'status', data: { id: 2, step: 'energy_planning', label: '计算多属性效用排序', status: 'running', detail: { public_args: { mode: 'utility_v2', city: '北京' } } } }
          ]
        });
      }
      if (pollStep === 2) {
        return json({
          status: 'running',
          phase: '生成回答',
          cursor: 5,
          events: [
            { seq: 3, type: 'status', data: { id: 2, step: 'energy_planning', label: '计算多属性效用排序', status: 'done', duration_ms: 1380 } },
            { seq: 4, type: 'delta', data: { text: STREAM_CHUNKS[0] + STREAM_CHUNKS[1] } },
            { seq: 5, type: 'delta', data: { text: STREAM_CHUNKS[2] } }
          ]
        });
      }
      if (pollStep === 3) {
        return json({
          status: 'running',
          phase: '生成回答',
          cursor: 7,
          events: [
            { seq: 6, type: 'delta', data: { text: STREAM_CHUNKS[3] } },
            { seq: 7, type: 'delta', data: { text: STREAM_CHUNKS[4] } }
          ]
        });
      }
      return json({
        status: 'done',
        phase: '完成',
        cursor: 9,
        events: [
          { seq: 8, type: 'delta', data: { text: STREAM_CHUNKS[5] } },
          {
            seq: 9,
            type: 'result',
            data: {
              message: FULL_MESSAGE,
              conversation_id: 'conv_codex_demo',
              intent: 'energy_planning',
              suggestions: ['调整热水器预约时段', '查看本周节省估算'],
              personalization: PERSONALIZATION,
              trace: [
                { id: 1, step: 'profile', label: '核对四元作用域信念账本', status: 'done', duration_ms: 1120, detail: { summary: '已确认省钱优先目标' } },
                { id: 2, step: 'energy_planning', label: '计算多属性效用排序', status: 'done', duration_ms: 1380, detail: { public_args: { mode: 'utility_v2', city: '北京' } } }
              ]
            }
          }
        ],
        result: {
          message: FULL_MESSAGE,
          conversation_id: 'conv_codex_demo',
          intent: 'energy_planning',
          suggestions: ['调整热水器预约时段', '查看本周节省估算'],
          personalization: PERSONALIZATION,
          trace: [
            { id: 1, step: 'profile', label: '核对四元作用域信念账本', status: 'done', duration_ms: 1120, detail: { summary: '已确认省钱优先目标' } },
            { id: 2, step: 'energy_planning', label: '计算多属性效用排序', status: 'done', duration_ms: 1380, detail: { public_args: { mode: 'utility_v2', city: '北京' } } }
          ]
        }
      });
    }
    if (p.startsWith('/api/')) return json({});
    const name = p === '/' ? 'index.html' : path.basename(p);
    const file = name === 'travel-report.js'
      ? path.join(root, 'skills', 'low-carbon-travel', 'assets', 'report.js')
      : path.join(root, 'web', name);
    if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
    const ct = name.endsWith('.js') ? 'application/javascript; charset=utf-8'
      : name.endsWith('.css') ? 'text/css; charset=utf-8'
      : name.endsWith('.png') ? 'image/png'
      : name.endsWith('.jpg') ? 'image/jpeg'
      : 'text/html; charset=utf-8';
    res.writeHead(200, { 'Content-Type': ct });
    fs.createReadStream(file).pipe(res);

    function json(val, status = 200) {
      res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify(val));
    }
  });
  return { server, pollDelays };
}

(async () => {
  const { server, pollDelays } = startFixtureServer();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const baseUrl = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({ channel: 'msedge', headless: true });

  try {
    const viewports = [
      { name: 'desktop-1440', width: 1440, height: 900 },
      { name: 'desktop-1280', width: 1280, height: 820 },
      { name: 'mobile-390', width: 390, height: 844 },
      { name: 'mobile-360', width: 360, height: 740 }
    ];

    for (const vp of viewports) {
      const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      await context.addInitScript(() => {
        localStorage.setItem('green_agent_session_id', 'synthetic-token');
        localStorage.setItem('green_agent_account_id', 'synthetic-u1');
        localStorage.setItem('green_agent_user_id', 'synthetic-u1');
      });
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(baseUrl);
      await page.waitForFunction(() => document.querySelector('#header-user-area')?.textContent.includes('合成测试'));

      // 1. Send message and verify live Codex streaming state
      await page.locator('#message-input').fill('帮我安排北京3人家庭的省钱节能方案');
      await page.locator('.send-btn').click();
      await page.locator('.message.assistant.streaming').waitFor();

      // Verify single stop button replaces send button cleanly during streaming
      const sendHiddenDuringStream = await page.evaluate(() => {
        const stopVisible = document.querySelector('.stop-btn')?.classList.contains('visible');
        const sendDisplay = getComputedStyle(document.querySelector('.send-btn')).display;
        return { stopVisible, sendDisplay };
      });
      assert.equal(sendHiddenDuringStream.stopVisible, true);
      assert.equal(sendHiddenDuringStream.sendDisplay, 'none', 'send-btn must hide while stop-btn is visible');

      // Wait for live incremental markdown heading + strong tag INSIDE .stream-text BEFORE finish!
      await page.waitForFunction(() => {
        const el = document.querySelector('.message.assistant.streaming .stream-text');
        return el && el.querySelector('h3') && el.querySelector('strong') && !el.textContent.includes('###') && !el.textContent.includes('**');
      });

      // Verify trace-panel.live has NO broken 44px left margin
      const traceMarginLeft = await page.evaluate(() => {
        const el = document.querySelector('.message.assistant.streaming .trace-panel.live');
        return el ? parseFloat(getComputedStyle(el).marginLeft) : -1;
      });
      assert.equal(traceMarginLeft, 0, 'trace-panel.live must align flush (margin-left: 0)');

      if (vp.name === 'desktop-1280' || vp.name === 'mobile-390') {
        await page.screenshot({ path: path.join(outDir, `streaming-${vp.name}.png`) });
      }

      // Wait for completion
      await page.waitForFunction(() => !_isSending);

      // Verify delivered message has code copy bar, behavior scaffold card, and zero horizontal overflow
      const delivered = page.locator('#chat-container .message.assistant').last();
      assert.equal(await delivered.locator('.codex-code-block .codex-code-copy').count(), 1);
      assert.equal(await delivered.locator('pre code').count(), 1);
      assert.equal(await delivered.locator('.codex-intent-card').count(), 1);
      assert.match(await delivered.locator('.codex-intent-card').innerText(), /行动脚手架 · 准备/);
      assert.match(await delivered.locator('.codex-intent-card').innerText(), /20:30–22:00/);

      // Test code block copy button feedback
      await delivered.locator('.codex-code-copy').click();
      await page.waitForFunction(() => document.querySelector('.codex-code-copy')?.textContent === '已复制');

      // Expand trace and screenshot final clean state
      await delivered.locator('.trace-panel > summary').click();
      assert.notEqual(await delivered.locator('.trace-panel').getAttribute('open'), null);
      if (vp.name === 'desktop-1280' || vp.name === 'mobile-390') {
        await page.screenshot({ path: path.join(outDir, `settled-${vp.name}.png`) });
      }

      // Verify SmartAutoScroll detaches when user scrolls up and shows #codex-scroll-bottom
      if (vp.name === 'desktop-1280') {
        await page.evaluate(() => {
          for (let i = 0; i < 6; i++) {
            addMessage('assistant', '### 历史参考方案 ' + (i + 1) + '\n\n' + '保留多轮对话测试高度。'.repeat(28));
          }
          const box = document.getElementById('chat-container');
          box.scrollTop = 0;
          box.dispatchEvent(new Event('scroll'));
        });
        await page.waitForFunction(() => !document.getElementById('codex-scroll-bottom')?.hidden);
        assert.equal(await page.evaluate(() => window.CodexStream.scroll.isDetached()), true);
        // Pushing new auto-scroll must NOT hijack scrollTop back to bottom!
        await page.evaluate(() => { window.CodexStream.scroll.maybeScroll(); });
        const stayedTop = await page.evaluate(() => document.getElementById('chat-container').scrollTop < 80);
        assert.equal(stayedTop, true, 'SmartAutoScroll must not hijack scroll when user scrolled up');
        // Clicking floating button re-engages bottom
        await page.locator('#codex-scroll-bottom').click();
        await page.waitForFunction(() => document.getElementById('codex-scroll-bottom')?.hidden === true);
      }

      // Verify zero horizontal overflow
      const overflow = await page.evaluate(() => ({
        client: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth
      }));
      assert(overflow.scroll <= overflow.client + 1, `Horizontal overflow at ${vp.name}: ${JSON.stringify(overflow)}`);
      assert.deepEqual(errors, [], `Page errors at ${vp.name}: ${errors.join('; ')}`);
      await context.close();
    }

    // Verify adaptive poll delay dropped below legacy 900ms during active deltas
    assert(pollDelays.some(d => d < 550), `Expected fast adaptive poll (<550ms), got ${JSON.stringify(pollDelays)}`);
    console.log('PASS: Codex streaming UI verified across 1440/1280/390/360px', { pollDelays });
  } finally {
    await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
