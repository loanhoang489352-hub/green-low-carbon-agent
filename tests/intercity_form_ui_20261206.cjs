const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'web', 'index.html'), 'utf8');
  const start = html.indexOf('function closeTravelForm()');
  const end = html.indexOf('function renderAuthRecovery()', start);
  assert(start >= 0 && end > start);
  const browser = await chromium.launch({ headless: true, channel: process.env.PW_CHANNEL || undefined });
  try {
    const page = await browser.newPage();
    await page.setContent('<textarea id="message-input"></textarea>');
    await page.addScriptTag({content: `let _isSending=false; let sent=[]; function sendMessage(){sent.push(document.getElementById('message-input').value)}; function showFeedbackToast(){}; ${html.slice(start,end)}`});
    await page.evaluate(() => prepareTaskDraft('travel'));
    assert.equal(await page.locator('#travel-form-overlay').count(), 1);
    assert.equal(await page.locator('[data-destination]').count(), 4);
    await page.locator('[data-destination="南京"]').click();
    assert.equal(await page.locator('[name="destination"]').inputValue(), '南京');
    await page.addStyleTag({content: Array.from(html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g), m=>m[1]).join('\n')});
    fs.mkdirSync(path.join(__dirname,'../.dev-run/intercity-three-loops-20261206'),{recursive:true});
    for (const width of [1440,1280,390,360]) {
      await page.setViewportSize({width,height:900});
      await page.screenshot({path:path.join(__dirname,'../.dev-run/intercity-three-loops-20261206/form-'+width+'.png')});
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    }
    const from = page.locator('[name="origin"]'), to = page.locator('[name="destination"]');
    const submit = page.locator('.travel-intake-form button[type="submit"]');
    await from.fill('　 ');
    await submit.click();
    assert.equal(await from.evaluate(el=>el.validationMessage.includes('出发地')),true);
    await from.fill('北京南站');
    await to.fill('  ');
    await submit.click();
    assert.equal(await to.evaluate(el=>el.validationMessage.includes('目的地')),true);
    await page.locator('[data-destination="杭州"]').click();
    assert.equal(await to.evaluate(el=>el.validity.valid),true);
    assert.match(await page.locator('[data-route-hint]').innerText(),/杭州市|杭州的城市参考点/);
    assert.deepEqual(await page.evaluate(()=>sent),[]);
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
    await page.evaluate(()=>openTravelForm({request_kind:'route',origin:'北京南站',destination:'杭州'}));
    assert.match(await page.locator('[data-route-hint]').innerText(),/杭州的城市参考点/);
    await submit.click();
    assert.equal(await page.evaluate(()=>sent.at(-1)), '从北京南站到杭州怎么走？请规划低碳出行。');
    await page.evaluate(()=>openTravelForm({request_kind:'route',origin:'北京南站',destination:'杭州'}));
    await to.fill('杭州东站');
    assert.doesNotMatch(await page.locator('[data-route-hint]').innerText(),/杭州的城市参考点/);
    await submit.click();
    assert.equal(await page.evaluate(()=>sent.at(-1)), '从北京南站到杭州东站怎么走？请规划低碳出行。');
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
