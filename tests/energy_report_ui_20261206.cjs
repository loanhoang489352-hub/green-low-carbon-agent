const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const root = process.env.ENERGY_REPORT_ROOT || path.resolve(__dirname, '..');
const report = require(path.join(root, 'web', 'energy-report.js'));
const sample = {
  request_kind: 'energy', energy: {schema_version: 1, title: '家庭节能行动方案 · 省钱优先',
    basis: '按已确认的 3 人家庭及登记设备筛选。', estimate_note: '收益为情景估算，不代表实测或保证收益。',
    variants: {
      recommended: {title: '本次推荐', description: '先从这些行动中选一项尝试',
        rationale: '按已确认的设备适用条件排序。', distinction_note: '调整偏好后需重新规划。',
        actions: [{id: 'ac_filter', title: '清洁空调滤网', description: '按说明书检查滤网。',
          estimate_label: '节省量待核实', fit_reason: '已登记空调', source_ref: '设备说明书',
          missing_information: ['实际功率']}]},
      easy: {title: '少折腾优先', description: '先做低负担行动', rationale: '无需添置设备。',
        actions: [{id: 'fridge', title: '检查冰箱门封', description: '确认门封贴合。',
          estimate_label: '费用未知', source_ref: '设备说明书'}]}
    }
  }
};

assert.match(report.build(sample).html, /清洁空调滤网/);
assert.throws(() => report.build({request_kind: 'energy', energy: {schema_version: 1, variants: {}}}));
const attack = structuredClone(sample);
attack.energy.variants.recommended.actions[0].title = '<img src="https://evil.test/x" onerror="alert(1)">';
const escaped = report.build(attack).html;
assert(!escaped.includes('<img') && escaped.includes('&lt;img'));
assert(!escaped.includes('<script'));

(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const results = [];
  try {
    for (const width of [1280, 390]) {
      const context = await browser.newContext({viewport: {width, height: 900}, acceptDownloads: true});
      await context.addInitScript(() => {
        if (window !== window.top) return;
        localStorage.setItem('green_agent_session_id', 'synthetic');
        localStorage.setItem('green_agent_user_id', 'synthetic');
        localStorage.setItem('green_agent_account_id', 'synthetic');
      });
      const page = await context.newPage(), errors = [], remote = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin !== 'https://energy-report.test') {remote.push(url.origin); return route.abort();}
        if (url.pathname === '/travel-report.js') return route.fulfill({path: path.join(root, 'skills/low-carbon-travel/assets/report.js'), contentType: 'application/javascript'});
        if (!url.pathname.startsWith('/api/')) {
          const file = path.join(root, 'web', url.pathname === '/' ? 'index.html' : path.basename(url.pathname));
          return fs.existsSync(file) ? route.fulfill({path: file}) : route.fulfill({status: 404, body: ''});
        }
        let data = {};
        if (url.pathname === '/api/auth/check') data = {valid: true, username: '合成测试', user_id: 'synthetic'};
        else if (url.pathname === '/api/chat/capabilities') data = {transport: 'polling', runs: true};
        else if (url.pathname === '/api/health') data = {status: 'healthy'};
        return route.fulfill({json: data});
      });
      await page.goto('https://energy-report.test/');
      await page.waitForFunction(() => typeof addMessage === 'function' && !!window.EnergyReport);
      const savedUrl = '/api/reports/by-user/synthetic/2026/12/energy_plan_synthetic_1234567890abcdef.html';
      await page.evaluate(({data, url}) => addMessage('assistant', '本轮方案已生成。\n\n[查看完整方案、费用依据与今日行动卡](' + url + ')', [], [], [], data), {data: sample, url: savedUrl});
      const preview = page.locator('#chat-container .energy-report').first();
      await preview.waitFor();
      assert.equal(await preview.locator('iframe').getAttribute('sandbox'), '');
      await preview.frameLocator('iframe').getByRole('heading', {name: '家庭节能行动方案 · 省钱优先'}).waitFor();
      assert.match(await preview.frameLocator('iframe').locator('body').innerText(), /本页是本轮对话方案摘要/);
      assert.equal(await page.locator('.answer-body a[href^="/api/reports/"]').count(), 1, 'saved full report link remains');
      assert.equal(await preview.locator('a.report-open').getAttribute('href'), 'https://energy-report.test' + savedUrl, 'toolbar opens the existing same-origin full report');
      results.push({width, check: 'Summary preview and saved full-report link coexist'});
      await preview.getByRole('button', {name: '展开阅读'}).click();
      const dialog = page.getByRole('dialog', {name: '完整阅读家庭节能方案摘要'});
      await dialog.waitFor();
      assert(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
      await page.keyboard.press('Escape'); await dialog.waitFor({state: 'detached'});
      results.push({width, check: 'Expand, Escape and responsive dialog'});
      const downloadPromise = page.waitForEvent('download');
      await preview.getByRole('button', {name: '下载 HTML'}).click();
      const download = await downloadPromise;
      const output = path.join(root, 'tests', '.artifacts', 'energy-report'); fs.mkdirSync(output, {recursive: true});
      const destination = path.join(output, 'summary-' + width + '.html'); await download.saveAs(destination);
      const offline = await context.newPage(); await offline.goto('file:///' + destination.replace(/\\/g, '/'));
      assert.match(await offline.locator('body').innerText(), /清洁空调滤网/); await offline.close();
      results.push({width, check: 'HTML download readable offline'});
      await page.evaluate(data => addMessage('assistant', '只看方案，不保存。', [], [], [], data), sample);
      assert.equal(await page.locator('#chat-container .energy-report').count(), 2);
      assert.equal(await page.locator('#chat-container .message').last().locator('a[href^="/api/reports/"]').count(), 0);
      assert.equal(await page.locator('#chat-container .energy-report').last().locator('a.report-open').count(), 0);
      assert.equal(await page.evaluate(data => EnergyReport.mount(document.querySelector('#chat-container .message:last-child .message-content'), data), sample), false);
      results.push({width, check: 'Preview-only and repeated mount remain honest'});
      await page.evaluate(() => addMessage('assistant', '请补充家庭信息。', [], [], [], {request_kind: 'energy', energy: {schema_version: 1, variants: {}}}));
      assert.equal(await page.locator('#chat-container .message').last().locator('.energy-report').count(), 0);
      results.push({width, check: 'No actionable plan creates no report'});
      await page.evaluate(data => addMessage('assistant', '[外部链接](https://evil.test/api/reports/by-user/synthetic/2026/12/report.html)', [], [], [], data), sample);
      assert.equal(await page.locator('#chat-container .energy-report').last().locator('a.report-open').count(), 0);
      results.push({width, check: 'Cross-origin lookalike cannot become full-report toolbar link'});
      await page.evaluate(data => addMessage('assistant', '恶意文本测试。', [], [], [], data), attack);
      const malicious = page.locator('#chat-container .energy-report').last().frameLocator('iframe');
      await malicious.getByRole('heading').first().waitFor();
      assert.equal(await malicious.locator('img,script').count(), 0);
      assert.deepEqual(errors, []); assert.deepEqual(remote, []);
      results.push({width, check: 'HTML data inert and no remote request'});
      await page.screenshot({path: path.join(output, 'preview-' + width + '.png'), animations: 'disabled'});
      await context.close();
    }
  } finally {await browser.close();}
  console.log(JSON.stringify({passed: results.length, results}));
})().catch(error => {console.error(error); process.exitCode = 1;});
