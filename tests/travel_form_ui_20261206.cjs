const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
  const start = html.indexOf('function closeTravelForm()');
  const end = html.indexOf('function renderAuthRecovery()', start);
  assert(start >= 0 && end > start);
  const browser = await chromium.launch({ headless: true,
    ...(process.env.GREEN_AGENT_BROWSER_EXECUTABLE ? {executablePath: process.env.GREEN_AGENT_BROWSER_EXECUTABLE} : {}) });
  try {
    const page = await browser.newPage();
    await page.setContent('<div id="chat-container"></div><textarea id="message-input"></textarea>');
    await page.addScriptTag({content: `let _isSending=false; let sent=[]; function sendMessage(){sent.push(document.getElementById('message-input').value)}; function showFeedbackToast(){}; ${html.slice(start,end)}`});
    await page.evaluate(() => prepareTaskDraft('travel'));
    assert.equal(await page.locator('#travel-form-overlay').count(), 1);
    assert.equal(await page.locator('#chat-container > #travel-form-overlay').count(), 1);
    await page.locator('[name="origin"]').fill('北京西单');
    await page.locator('[name="destination"]').fill('北京国贸');
    await page.locator('.travel-intake-form button[type="submit"]').click();
    assert.deepEqual(await page.evaluate(() => sent), ['从北京西单到北京国贸怎么走？请规划低碳出行。']);
    assert.equal(await page.locator('#travel-form-overlay').count(), 0);
    assert.equal(await page.evaluate(() => needsTravelForm({request_kind:'route', missing_fields:['origin'], routes:[]})), true);
    assert.equal(await page.evaluate(() => needsTravelForm({request_kind:'route', routes:[{}]})), false);
    await page.evaluate(() => openTravelForm({request_kind:'route', origin:'北京西单', destination:'北京国贸'}));
    assert.equal(await page.locator('[name="origin"]').inputValue(), '北京西单');
    await page.locator('[data-close]').click();
    assert.equal(await page.locator('#travel-form-overlay').count(), 0);
    await page.evaluate(() => openTravelIntakeForm(['days', 'origin']));
    assert.equal(await page.locator('.travel-intake-form span').textContent(), '行程天数');
    await page.locator('[name="answer"]').fill('2');
    await page.locator('.travel-intake-form button[type="submit"]').click();
    assert.deepEqual(await page.evaluate(() => sent).then(items => items.at(-1)), '2天');
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
