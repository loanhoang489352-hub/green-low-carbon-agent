const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {chromium} = require('playwright');

(async () => {
  const root = path.resolve(__dirname, '..');
  const releaseRecord = JSON.parse(fs.readFileSync(path.join(root, '.public-run', 'release.json'), 'utf8'));
  const manifest = JSON.parse(fs.readFileSync(path.join(releaseRecord.release, 'manifest.json'), 'utf8')).files;
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const base = 'https://greenagent.top';
  try {
    for (const asset of ['visual-system.css', 'skills.js', 'pet-companion.js']) {
      const response = await context.request.get(`${base}/${asset}?frontend=20261206`, {timeout: 30000});
      assert.equal(response.status(), 200, asset);
      const hash = crypto.createHash('sha256').update(await response.body()).digest('hex');
      assert.equal(hash, manifest[`web/${asset}`], `${asset} production hash`);
    }
    const linkedCss = await context.request.get(base + '/visual-system.css?v=20261206.1', {timeout: 30000});
    const linkedCssHash = crypto.createHash('sha256').update(await linkedCss.body()).digest('hex');
    assert.equal(linkedCssHash, manifest['web/visual-system.css'], 'page stylesheet query must match release');
    const response = await page.goto(base + '/?frontend=20261206', {waitUntil: 'domcontentloaded', timeout: 30000});
    assert.equal(response.status(), 200);
    await page.waitForSelector('.welcome h2');
    const layout = await page.evaluate(() => ({
      columns: getComputedStyle(document.querySelector('.container')).gridTemplateColumns,
      css: [...document.styleSheets].some(sheet => sheet.href && sheet.href.includes('visual-system.css')),
      petCompact: document.querySelector('#eco-companion').classList.contains('is-compact')
    }));
    assert(layout.css && layout.columns.includes('216px'), `desktop layout ${JSON.stringify(layout)}`);
    assert(layout.petCompact, 'new visitor pet compact');
    const output = path.join(root, 'tests', '.artifacts', 'market-redesign');
    fs.mkdirSync(output, {recursive: true});
    await page.screenshot({path: path.join(output, 'public-welcome-desktop.png')});
    await page.locator('.tab[data-tab="skills"]').click();
    await page.waitForSelector('[data-market-login]', {timeout: 30000});
    assert.equal(await page.locator('#skill-count').innerText(), '—', 'guest count is unknown');
    await page.screenshot({path: path.join(output, 'public-market-desktop.png')});
    await page.setViewportSize({width: 390, height: 844});
    await page.waitForTimeout(250); // Let the navigation color transition settle after resizing.
    const overflow = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      market: document.querySelector('#skills-tab').scrollWidth - document.querySelector('#skills-tab').clientWidth,
      inactiveNavColor: getComputedStyle(document.querySelector('.tab[data-tab="profile"]')).color,
      inactiveNavOpacity: getComputedStyle(document.querySelector('.tab[data-tab="profile"]')).opacity,
      mobileRuleActive: matchMedia('(max-width: 900px)').matches,
      navSelectorMatches: document.querySelector('.tab[data-tab="profile"]').matches('body .tabs .tab:not(.active)'),
      navInlineColor: document.querySelector('.tab[data-tab="profile"]').style.color
    }));
    assert(overflow.page <= 1 && overflow.market <= 1, `public mobile overflow ${JSON.stringify(overflow)}`);
    assert.equal(overflow.inactiveNavColor, 'rgb(66, 95, 79)', 'mobile navigation contrast');
    await page.screenshot({path: path.join(output, 'public-market-mobile.png')});
    await page.locator('[data-market-login]').click();
    assert(await page.locator('.auth-modal-overlay').count() > 0, 'login entry should open modal');
    assert.deepEqual(errors, [], 'public page exceptions');
    console.log(JSON.stringify({status: 'passed', assets: 3, guest_market_login: true, mobile_overflow: overflow, page_errors: errors}));
  } finally {
    await context.close(); await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
