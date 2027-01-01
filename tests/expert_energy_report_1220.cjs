// Offline browser check. Set PYTHON to the project interpreter.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const root = path.resolve(__dirname, '..');
const demo = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-B', '-c', String.raw`
import json
from agent.html_reporter import HTMLReporter
from agent.sandbox_runtime import audit_html_artifact

def render(key):
    action = {"id":"washer","title":"凑够一桶再洗衣","category":"electricity",
              "description":"按洗衣机建议容量装载","fit_reason":"有洗衣机"}
    if key == "normal":
        action["difficulty"] = 1
    profile = {"city":"上海", "monthly_electricity_bill":280} if key == "normal" else {}
    plan = {"id":"demo-1", "actions":[] if key == "empty" else [action]}
    scaffold = {"stage":"行动", "if_then_plan":{"cue":"整理衣物时",
                "action":action["title"], "fallback":"换一天\n再试,一次;即可"}}
    if key == "unsafe":
        scaffold["if_then_plan"]["cue"] = "</script><em>文字</em>"
    html = HTMLReporter().render_energy_plan(user_id="demo", profile=profile,
        profile_sources={}, plan=plan, behavior_scaffold=scaffold, anti_hallu_passed=key != "blocked")
    assert audit_html_artifact(html).passed
    return html
print(json.dumps({name:render(name) for name in ["normal","empty","blocked","unsafe"]}))
`], {cwd:root, encoding:'utf8', maxBuffer:6 * 1024 * 1024,
    env:{...process.env, PYTHONUTF8:'1', PYTHONPATH:path.join(root,'src')}}));

async function calendar(page) {
  const [download] = await Promise.all([
    page.waitForEvent('download'), page.locator('#btn-energy-ics').click(),
  ]);
  assert.equal(download.suggestedFilename(), 'energy_if_then_reminder.ics');
  return fs.readFileSync(await download.path(), 'utf8');
}

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const failures = [];
  try {
    for (const width of [1440,1280,390,360]) {
      const page = await browser.newPage({viewport:{width,height:880},timezoneId:'Asia/Shanghai'});
      page.setDefaultTimeout(4500);
      page.on('pageerror', e => failures.push(e.message));
      await page.route(/^https?:/, route => { failures.push('unexpected network'); return route.abort(); });
      await page.setContent(demo.normal);
      await page.waitForSelector('#utility-sim-list > div');
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.match(await page.locator('.home-step').innerText(), /按自己的节奏继续/);
      assert(!/月电费暂按/.test(await page.locator('body').innerText()));
      await page.locator('.home-meta summary').press('Enter');
      assert(await page.locator('.home-meta').evaluate(el => el.open));
      await page.locator('#home-time').fill('08:35');
      const once = await calendar(page);
      assert(!once.includes('RRULE:'));
      assert.match(once,/DTSTART:\d{8}T003500Z/);
      assert(once.includes('换一天\\n再试\\,一次\\;即可'));
      assert(once.includes('BEGIN:VALARM'));
      await page.locator('#home-count').selectOption('3');
      assert((await calendar(page)).includes('RRULE:FREQ=DAILY;COUNT=3'));
      assert.match(await page.locator('#home-status').innerText(), /08:35.*3 次/);
      await page.locator('[data-eb="family"]').press('Space');
      assert.equal(await page.locator('[data-eb][aria-pressed=true]').count(),1);
      assert.match(await page.locator('#energy-barrier-tip').innerText(), /个人独立行动/);
      assert.match(await page.locator('[data-home-fallback]').first().innerText(), /个人独立行动/);
      assert((await calendar(page)).includes('个人独立行动'));
      await page.locator('[data-eb="reset"]').click();
      assert((await calendar(page)).includes('换一天'));
      await page.locator('#sim-sub').fill('8000');
      assert.match(await page.locator('#sim-out-sub').innerText(), /¥1200/);
      await page.locator('[data-variant-tab]').first().press('ArrowRight');
      assert.equal(await page.locator('[data-variant-tab]').nth(1).getAttribute('aria-selected'),'true');
      if (width === 360) {
        for (const key of ['blocked','empty','unsafe']) {
          await page.setContent(demo[key]);
          assert.match(await page.locator('body').innerText(), /月电费暂按 220 元举例/);
          assert.equal(await page.locator('#btn-energy-ics').count(), key === 'unsafe' ? 1 : 0);
          assert.equal(await page.locator('.home-step em').count(),0);
        }
      }
      await page.close();
      console.log('PASS',width);
    }
    assert.deepEqual(failures,[]);
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode=1;});
