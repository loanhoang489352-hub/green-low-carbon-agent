const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {chromium} = require('playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const release = JSON.parse(fs.readFileSync(path.join(root, '.public-run/release.json'), 'utf8')).release;
  const manifest = JSON.parse(fs.readFileSync(path.join(release, 'manifest.json'), 'utf8')).files;
  const sample = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/travel_report_v1.json'), 'utf8'));
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const context = await browser.newContext({viewport: {width: 390, height: 844}, acceptDownloads: true});
  const page = await context.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    const base = 'https://greenagent.top';
    const asset = await context.request.get(base + '/travel-report.js?v=20261208.1', {timeout: 30000});
    assert.equal(asset.status(), 200);
    assert.equal(crypto.createHash('sha256').update(await asset.body()).digest('hex'), manifest['skills/low-carbon-travel/assets/report.js']);
    const ready = await context.request.get(base + '/api/ready', {timeout: 30000});
    assert.equal(ready.status(), 200);
    await page.goto(base + '/?travel-report=20261208', {waitUntil: 'domcontentloaded', timeout: 30000});
    await page.waitForFunction(() => typeof addMessage === 'function' && !!window.TravelReport);
    await page.evaluate(data => addMessage('assistant', '公开合成出行结果', [], [], [], data), sample);
    const report = page.locator('.travel-report').first(); await report.waitFor();
    assert.equal(await report.locator('iframe').getAttribute('sandbox'), '');
    await report.frameLocator('iframe').getByRole('heading', {name: '交通方式对比'}).waitFor();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert(overflow <= 1, 'mobile horizontal overflow');
    const output = path.join(root, 'tests/.artifacts/travel-report'); fs.mkdirSync(output, {recursive: true});
    await page.screenshot({path: path.join(output, 'public-mobile-20261208.png'), animations: 'disabled'});
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({status: 'passed', asset_sha: true, ready: true, public_synthetic_preview: true, mobile_overflow: overflow}));
  } finally {await context.close(); await browser.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
