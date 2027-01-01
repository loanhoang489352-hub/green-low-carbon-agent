const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const path = require('node:path');
const fs = require('node:fs');
(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const ctx = await browser.newContext();
  const pages = [await ctx.newPage(), await ctx.newPage()];
  let weights = {carbon:.5,cost:.5,time:0,comfort:0}, revision=1, conflict=false, posted=0;
  const errors = [];
  try {
    await ctx.addInitScript(() => {
      localStorage.setItem('green_agent_session_id','test-sync');
      localStorage.setItem('green_agent_account_id','test-sync-owner');
    });
    await ctx.route('**/*', async r => {
      const u = new URL(r.request().url()), p = u.pathname;
      if (u.host !== 'demo.invalid') return r.abort();
      const file = path.join(__dirname,'../web',p==='/'?'index.html':path.basename(p));
      if (!p.startsWith('/api/') && fs.existsSync(file)) return r.fulfill({path:file});
      if(p==='/api/utility-weights'){
        if(r.request().method()==='POST'){
          const data=r.request().postDataJSON();
          posted++;
          await new Promise(resolve=>setTimeout(resolve,250));
          if(conflict || data.expected_revision!==revision) return r.fulfill({status:409,json:{ok:false}});
          weights=data.weights;revision++;
        }
        return r.fulfill({json:{ok:true,weights,revision}});
      }
      if(p==='/api/live-state') return r.fulfill({json:{ok:true,profile:'s1',preferences:{travel:{revision,weights}}}});
      return r.fulfill({json:{ok:true,valid:true,username:'demo',user_id:'test-sync-owner',conversations:[],count:0}});
    });
    for(const page of pages) {
      page.on('pageerror', e=>errors.push(e.message));
      await page.goto('https://demo.invalid/');
      await page.evaluate(async()=>{
        await authReady;
        const host=document.createElement('div'); document.body.prepend(host);
        UtilityMixer.mountTravel(host,{routes:[{type:'步行',duration_min:40,carbon_kg:0},{type:'地铁',duration_min:10,carbon_kg:1}]});
      });
      await page.waitForFunction(()=>document.querySelector('.umx-status').textContent.includes('已载入'));
      await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
    }
    const [a,b]=pages;
    await a.evaluate(()=>{
      document.querySelectorAll('.umx-preset')[1].click();
      document.querySelector('.umx .primary').click();
      window.flushed=UtilityMixer.flush(sessionId);
    });
    assert(await a.evaluate(()=>UtilityMixer.pending(sessionId)));
    assert(await a.evaluate(()=>window.flushed));
    await b.waitForFunction(()=>document.querySelector('.umx-status').textContent.includes('已同步'),null,{timeout:9000});
    assert.equal(revision,2);
    conflict=true;
    await a.evaluate(()=>{
      document.querySelectorAll('.umx-preset')[2].click();
      document.querySelector('.umx .primary').click();
      document.querySelector('#message-input').value='保留这句';
      window.blocked=sendMessage();
    });
    await a.evaluate(()=>window.blocked);
    assert.equal(await a.locator('#message-input').inputValue(),'保留这句');
    assert((await a.locator('.umx-status').innerText()).includes('未保存'));
    assert.equal(posted,2);
    assert.equal(revision,2);
    assert.deepEqual(errors,[]);
    console.log('PASS two tabs, pending saves, conflict, draft preservation');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
