const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(__dirname, '..');
function gate() { let resolve; const promise = new Promise(r=>resolve=r); return {promise,resolve}; }
(async()=>{
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const context = await browser.newContext(); const page = await context.newPage();
  const errors = []; const waiting = {};
  page.on('pageerror',error=>errors.push(error.message));
  await context.addInitScript(()=>{
    localStorage.setItem('green_agent_session_id','account-a-token');
    localStorage.setItem('green_agent_account_id','account-a');
    localStorage.setItem('green_agent_user_id','user-a');
  });
  await page.route('**/*',async route=>{
    const request=route.request(),u=new URL(request.url());
    if(u.origin!=='https://identity.test')return route.abort();
    if(!u.pathname.startsWith('/api/')) {
      const file=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    let data={};
    if(u.pathname==='/api/auth/check')data={valid:true,username:'账号A',user_id:'user-a'};
    if(u.pathname==='/api/conversations') {
      waiting.list=gate(); await waiting.list.promise;
      data={conversations:[{conversation_id:'a-history',preview:'账号A私密历史'}]};
    }
    if(u.pathname==='/api/conversation/history') {
      waiting.history=gate(); await waiting.history.promise;
      data={history:[{role:'assistant',content:'账号A私密回答'}]};
    }
    if(u.pathname.startsWith('/api/personalization/') && waiting.armProfile) {
      waiting.profile=gate(); await waiting.profile.promise;
      data={context:{basic_info_summary:'账号A私密画像',knowledge_level:'advanced'}};
    }
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  async function swap() {
    await page.evaluate(()=>{clearAuthSession();sessionId='account-b-token';accountId='account-b';userId='user-b';loggedInUsername='账号B';renderLoggedInStatus();});
  }
  async function waitGate(key) {
    const until=Date.now()+5000; while(!waiting[key]&&Date.now()<until)await new Promise(r=>setTimeout(r,10)); assert(waiting[key]);
  }
  try {
    await page.goto('https://identity.test/');await page.getByText('账号A',{exact:true}).waitFor();
    await page.locator('#history-toggle-btn').click(); await waitGate('list'); await swap(); waiting.list.resolve();
    await page.waitForTimeout(100); assert.equal(await page.getByText('账号A私密历史',{exact:true}).count(),0);
    const historyPromise=page.evaluate(()=>openConversation('a-history')); await waitGate('history');
    await page.evaluate(()=>clearAuthSession());waiting.history.resolve();await historyPromise;
    assert.equal(await page.getByText('账号A私密回答',{exact:true}).count(),0);
    assert.equal(await page.evaluate(()=>conversationId),null);
    await swap();waiting.armProfile=true;
    const profilePromise=page.evaluate(()=>loadProfile());await waitGate('profile');
    await page.evaluate(()=>clearAuthSession());waiting.profile.resolve();await profilePromise;
    assert.equal(await page.getByText('账号A私密画像',{exact:true}).count(),0);
    assert.deepEqual(errors,[]);
    console.log('PASS: late history list, conversation and profile cannot refill another identity');
  } finally {await context.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
