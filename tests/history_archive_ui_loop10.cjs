const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const url = process.env.ARCHIVE_UI_URL;
const output = process.env.ARCHIVE_UI_OUTPUT;
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try {
    const context=await browser.newContext({viewport:{width:390,height:900}});
    await context.addInitScript(()=>{
      localStorage.setItem('green_agent_session_id','synthetic-token');
      localStorage.setItem('green_agent_account_id','synthetic-account');
      localStorage.setItem('green_agent_user_id','synthetic-a');
      localStorage.setItem('green_agent_conversation_id','owned');
    });
    const requests=[],errors=[];
    const page=await context.newPage();
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',request=>requests.push({path:new URL(request.url()).pathname,method:request.method()}));
    await context.route('**/*',route=>new URL(route.request().url()).origin===new URL(url).origin?route.continue():route.abort());
    await page.goto(url); await page.evaluate(()=>authReady);
    assert.equal(await page.locator('#chat-container .message').count(),0,'refresh must stay a new blank conversation');
    assert.equal(requests.filter(r=>r.path==='/api/conversations'||r.path==='/api/conversation/history').length,0);
    await page.locator('#history-toggle-btn').click();
    await page.locator('#history-panel .history-item').waitFor();
    assert.equal(await page.locator('#history-panel .history-item').count(),1);
    await page.locator('#history-panel .history-item').click();
    await page.locator('.itinerary-card').waitFor();
    await page.locator('.energy-card').waitFor();
    await page.waitForFunction(()=>document.querySelectorAll('.svg-markers circle').length===2);
    assert.match(await page.locator('.energy-card').innerText(),/冰箱检查/);
    assert.doesNotMatch(await page.locator('#chat-container').innerText(),/private-/);
    const get=await page.evaluate(async()=>{
      const response=await fetch('/api/conversation/owned?user_id=synthetic-b',{headers:getAuthHeaders()});
      return {status:response.status,body:await response.json()};
    });
    assert.equal(get.status,200); assert.equal(get.body.history.length,3);
    assert(!JSON.stringify(get.body).includes('private-'),'wire format must omit internal metadata');
    const forbidden=await page.evaluate(async()=>{
      const response=await fetch('/api/conversation/other',{headers:getAuthHeaders()});
      return response.status;
    });
    assert.equal(forbidden,404);
    assert.equal(requests.filter(r=>r.path.startsWith('/api/chat/')&&r.method==='POST').length,0);
    for(const width of [320,390,1280]){
      await page.setViewportSize({width,height:1000});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2));
      await page.screenshot({path:path.join(output,`history-${width}.png`)});
    }
    assert.deepEqual(errors,[]);
    const result={passed:true,browser:'Microsoft Edge headless',viewports:[320,390,1280],
      checks:['blank refresh','explicit owner-scoped list','real POST history','travel markers','household card',
        'real GET history with ignored user_id','foreign 404','no internal metadata','no chat POST','layout'],
      backend:'actual read-only SQLite routes; agent property forbidden',external_providers:0,requests:requests.length};
    fs.writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
    await context.close();
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
