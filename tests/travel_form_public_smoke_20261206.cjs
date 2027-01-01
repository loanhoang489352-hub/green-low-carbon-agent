const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    await page.goto('https://greenagent.top/', { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.locator('.travel-entry').click({ timeout: 10000 });
    const overlay = page.locator('#travel-form-overlay');
    await overlay.waitFor({ state: 'visible', timeout: 5000 });
    assert.equal(await overlay.locator('[name="origin"]').count(), 1);
    assert.equal(await overlay.locator('[name="destination"]').count(), 1);
    await overlay.locator('[name="origin"]').fill('公开测试起点');
    await overlay.locator('[data-close]').click();
    assert.equal(await page.locator('#travel-form-overlay').count(), 0);
    console.log('public travel form opened, accepted input and closed without submission');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
