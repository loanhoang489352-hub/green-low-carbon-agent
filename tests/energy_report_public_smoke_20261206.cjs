const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {chromium} = require('playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const release = JSON.parse(fs.readFileSync(path.join(root, '.public-run/release.json'), 'utf8')).release;
  const manifest = JSON.parse(fs.readFileSync(path.join(release, 'manifest.json'), 'utf8')).files;
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const context = await browser.newContext({viewport: {width: 390, height: 844}});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    const base = 'https://greenagent.top';
    const asset = await context.request.get(base + '/energy-report.js?v=20261206.1', {timeout: 30000});
    assert.equal(asset.status(), 200);
    assert.equal(crypto.createHash('sha256').update(await asset.body()).digest('hex'), manifest['web/energy-report.js']);
    const ready = await context.request.get(base + '/api/ready', {timeout: 30000});
    assert.equal(ready.status(), 200);
    await page.goto(base + '/?energy-report=20261206', {waitUntil: 'domcontentloaded', timeout: 30000});
    await page.waitForFunction(() => typeof addMessage === 'function' && !!window.EnergyReport);
    await page.evaluate(() => {
      addMessage('assistant', '这是公开合成测试，不保存报告。', [], [], [], {
        request_kind: 'energy', energy: {schema_version: 1, title: '合成家庭行动方案',
          basis: '仅用于页面显示检查', estimate_note: '未知收益不按零处理',
          variants: {recommended: {title: '本次推荐', description: '核对设备后再行动',
            actions: [{id: 'sample', title: '检查合成设备', description: '仅合成测试',
              estimate_label: '节省量待核实', source_ref: '合成来源'}]}}}
      });
    });
    const report = page.locator('.energy-report').first(); await report.waitFor();
    assert.equal(await report.locator('iframe').getAttribute('sandbox'), '');
    await report.frameLocator('iframe').getByRole('heading', {name: '合成家庭行动方案'}).waitFor();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(overflow <= 1, 'mobile horizontal overflow');
    const output = path.join(root, 'tests/.artifacts/energy-report'); fs.mkdirSync(output, {recursive: true});
    await page.screenshot({path: path.join(output, 'public-mobile.png'), animations: 'disabled'});
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({status: 'passed', asset_sha: true, ready: true, public_synthetic_preview: true, mobile_overflow: overflow, page_errors: errors}));
  } finally {await context.close(); await browser.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
