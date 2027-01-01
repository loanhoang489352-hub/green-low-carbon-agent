// Isolate the HTML returned by the real handler. All other network resources stall.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve(__dirname, '..');
const html = execFileSync(process.env.APP_PYTHON || 'python', ['-B','-c',
  'from pathlib import Path; from server.startup_assets import _render; import sys; sys.stdout.buffer.write(_render(Path("web/index.html"),0)[0])'],
  { cwd:root, env:{...process.env,PYTHONPATH:'src'},maxBuffer:2*1024*1024 });
const crypto = require('node:crypto');
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try {
    const checks=[];
    for (const width of [1440,1280,390,360]){
      const page=await browser.newPage({viewport:{width,height:840}});
      const errors=[], requested=[];
      page.on('pageerror',e=>errors.push(e.message));
      let unblock;
      const stall=new Promise(resolve=>{unblock=resolve});
      await page.route('**/*',async route=>{
        if(route.request().isNavigationRequest() && route.request().url()==='https://app.test/'){
          return route.fulfill({status:200,contentType:'text/html; charset=utf-8',body:html});
        }
        requested.push(new URL(route.request().url()).pathname);
        await stall;
        await route.abort().catch(()=>{});
      });
      const start=Date.now();
      await page.goto('https://app.test/',{waitUntil:'load',timeout:8000});
      const milliseconds=Date.now()-start;
      const input=page.locator('#message-input');
      await input.fill('继续之前的节能任务',{timeout:2000});
      assert.equal(await input.inputValue(),'继续之前的节能任务');
      assert.ok(await page.locator('.send-btn').first().isVisible());
      assert.equal(await page.locator('#startup-note').count(),0);
      assert.deepEqual(await page.evaluate(()=>['StreamClient','SkillMarket','MemoryHub','MemoryContinuity','mountEnergyCard','renderTravelMap','sendMessage'].filter(k=>!window[k])),[]);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
      assert.deepEqual(requested.filter(k=>/\.(js|css)$/.test(k)),[]);
      assert.deepEqual(errors,[]);
      if (process.env.STARTUP_EVIDENCE) await page.screenshot({path:path.join(process.env.STARTUP_EVIDENCE,'startup-'+width+'.png')});
      checks.push({width,milliseconds});
      unblock();
      await page.close();
    }
    console.log(JSON.stringify({pass:true,checks,sha256:crypto.createHash('sha256').update(html).digest('hex')}));
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
