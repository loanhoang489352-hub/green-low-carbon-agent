const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const root = path.resolve(__dirname, '..');
const gate = () => { let resolve; return { promise: new Promise(done => resolve = done), get resolve() { return resolve; } }; };
let browser;
async function fixture({transport='sse', expireAt='submit', different=false}={}) {
  const context = await browser.newContext({viewport:{width:390,height:844}});
  await context.addInitScript(() => {
    localStorage.setItem('green_agent_session_id','synthetic-old-token');
    localStorage.setItem('green_agent_account_id','synthetic-account');
    localStorage.setItem('green_agent_user_id','synthetic-user');
  });
  const page = await context.newPage(), requests=[], errors=[];
  let expire=true, historyGate=null;
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const req=route.request(),u=new URL(req.url()),p=u.pathname;
    if(u.origin!=='https://auth-recovery.test')return route.abort();
    if(!p.startsWith('/api/')) {
      const file=path.join(root,'web',p==='/'?'index.html':path.basename(p));
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    requests.push({p,method:req.method(),body:req.method()==='POST'?req.postDataJSON():null,auth:req.headers().authorization});
    if(expire && ((expireAt==='capabilities'&&p==='/api/chat/capabilities') ||
       (expireAt==='submit'&&['/api/chat/stream-trace','/api/chat/jobs'].includes(p)) ||
       (expireAt==='poll'&&p.startsWith('/api/chat/jobs/')))) {
      expire=false;return route.fulfill({status:401,contentType:'application/json',body:'{}'});
    }
    let data={};
    if(p==='/api/auth/check')data={valid:true,username:'合成账户',user_id:'synthetic-user'};
    else if(p==='/api/auth/login')data={status:'success',session_id:'synthetic-new-token',account_id:different?'synthetic-other-account':'synthetic-account',user_id:different?'synthetic-other-user':'synthetic-user',username:different?'其他合成账户':'合成账户',first_login:false};
    else if(p==='/api/onboarding/status')data={completed:true,dismissed:false};
    else if(p==='/api/chat/capabilities')data={transport};
    else if(p==='/api/chat/jobs')data={job_id:'synthetic_job_1234567890',status:'running'};
    else if(p.startsWith('/api/chat/jobs/'))data={status:'done',cursor:0,events:[],result:{message:'合成恢复回答',conversation_id:'synthetic-conversation'}};
    else if(p==='/api/chat/stream-trace')return route.fulfill({contentType:'text/event-stream',body:'event: done\ndata: '+JSON.stringify({message:'合成恢复回答',conversation_id:'synthetic-conversation'})+'\n\n'});
    else if(p==='/api/conversation/history' && historyGate){await historyGate.promise;return route.fulfill({status:401,contentType:'application/json',body:'{}'});}
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('https://auth-recovery.test/');
  await page.evaluate(()=>authReady);
  return {page,context,requests,errors,holdHistory:()=>historyGate=gate()};
}
async function send(t,text='合成本轮失败草稿') {
  await t.page.locator('#message-input').fill(text);
  await t.page.locator('.send-btn').click();
  await t.page.waitForFunction(()=>!_isSending);
}
async function login(t) {
  if (!await t.page.locator('#auth-modal-overlay').isVisible()) await t.page.locator('#auth-recovery-status button').click();
  await t.page.locator('#login-username').fill('synthetic');
  await t.page.locator('#login-password').fill('synthetic-password');
  await t.page.locator('#login-submit').click();
  await t.page.waitForFunction(()=>sessionId==='synthetic-new-token');
}
(async()=>{
  browser=await chromium.launch({channel:'msedge',headless:true});
  for(const expireAt of ['submit','capabilities']) {
    const t=await fixture({expireAt});
    try {
      await send(t);
      assert.equal(await t.page.evaluate(()=>sessionId),null);
      await t.page.locator('#auth-recovery-status').waitFor({state:'visible'});
      assert.equal(await t.page.locator('#message-input').inputValue(),'合成本轮失败草稿');
      await t.page.locator('.send-btn').click();
      assert(await t.page.locator('#auth-modal-overlay').isVisible(), 'expired personal draft cannot be accidentally submitted anonymously');
      await login(t);
      assert.equal(await t.page.locator('#message-input').inputValue(),'合成本轮失败草稿');
      assert.equal(t.requests.filter(r=>r.p==='/api/chat/stream-trace').length,expireAt==='submit'?1:0,'login never auto-sends');
      await t.page.locator('.send-btn').click();await t.page.waitForFunction(()=>!_isSending);
      assert.match(await t.page.locator('#chat-container').innerText(),/合成恢复回答/);
      assert.equal(t.requests.filter(r=>r.p==='/api/chat/stream-trace').at(-1).auth,'Bearer synthetic-new-token');
      assert.deepEqual(t.errors,[]);
      console.log('PASS '+expireAt+' 401 retains only failed draft; same-account login restores without automatic submission');
    } finally {await t.context.close();}
  }
  let t=await fixture({transport:'polling',different:true});
  try {
    await send(t);await t.page.locator('#auth-recovery-status').waitFor({state:'visible'});await login(t);
    assert.equal(await t.page.locator('#message-input').inputValue(),'');
    assert.equal(await t.page.locator('#auth-recovery-status').isVisible(),false);
    assert.doesNotMatch(await t.page.locator('#chat-container').innerText(),/合成本轮失败草稿/);
    assert.equal(t.requests.filter(r=>r.p==='/api/chat/jobs').length,1);
    assert.deepEqual(t.errors,[]);
    console.log('PASS other-account login discards previous owner draft and never replays POST');
  } finally {await t.context.close();}
  t=await fixture({transport:'polling',expireAt:'poll'});
  try {
    await send(t);await t.page.locator('#auth-recovery-status').waitFor({state:'visible'});
    assert.equal(await t.page.locator('#message-input').inputValue(),'','submitted job is not offered as a new POST draft');
    await login(t);
    await t.page.getByRole('button',{name:'继续获取本轮回答',exact:true}).click();
    await t.page.waitForFunction(()=>!_isSending);
    assert.match(await t.page.locator('#chat-container').innerText(),/合成恢复回答/);
    assert.equal(t.requests.filter(r=>r.p==='/api/chat/jobs').length,1,'accepted job resumes GET only');
    assert.equal(t.requests.filter(r=>r.p.startsWith('/api/chat/jobs/')&&r.method==='GET').length,2);
    assert.deepEqual(t.errors,[]);
    console.log('PASS polling 401 after acceptance resumes same job by GET with no duplicate submission');
  } finally {await t.context.close();}
  t=await fixture();
  try {
    const pending=t.holdHistory();
    await t.page.evaluate(()=>{window.historyPending=openConversation('synthetic-history');});
    await t.page.waitForFunction(()=>true);
    while(!t.requests.some(r=>r.p==='/api/conversation/history'))await new Promise(resolve=>setTimeout(resolve,10));
    await t.page.evaluate(()=>{resetIdentityViews();sessionId='synthetic-account-b-token';userId='synthetic-user-b';accountId='synthetic-account-b';});
    pending.resolve();await t.page.evaluate(()=>window.historyPending);
    assert.equal(await t.page.evaluate(()=>sessionId),'synthetic-account-b-token');
    assert.deepEqual(t.errors,[]);
    console.log('PASS late old-token 401 cannot log out current identity');
  } finally {await t.context.close();}
  await browser.close();
})().catch(async error=>{console.error(error);await browser?.close();process.exitCode=1;});
