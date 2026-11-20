// Real page with all API/browser traffic intercepted; synthetic identities only.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(process.env.COMMAND_UI_ROOT||path.join(__dirname,'..'));
const output=path.resolve(process.env.COMMAND_UI_OUTPUT||path.join(root,'.dev-run/architecture-loop58/ui'));
let browser;
const checks=[];
async function fixture(width=390){
 const context=await browser.newContext({viewport:{width,height:844}});
 await context.addInitScript(()=>{
  localStorage.setItem('green_agent_session_id','synthetic-token');
  localStorage.setItem('green_agent_account_id','synthetic-account');
  localStorage.setItem('green_agent_user_id','synthetic-user');
 });
 const page=await context.newPage(),requests=[],errors=[];
 const result={schema_version:1,status:'interrupted',conversation_id:'synthetic-saved',completion_verified:false,
   saved_response:{conversation_id:'synthetic-saved',message:'已归档的合成回答\n<img src=x onerror="window.injected=true">'}};
 let release=null,blocked=null;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),p=url.pathname;
  if(url.origin!=='https://command.test')return route.abort();
  if(!p.startsWith('/api/')){
   const file=path.join(root,'web',p==='/'?'index.html':path.basename(p));
   return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
  }
  requests.push({path:p,method:request.method()});
  let data={};
  if(p==='/api/auth/check')data={valid:true,username:'合成用户',user_id:'synthetic-user'};
  else if(p==='/api/onboarding/status')data={completed:true,dismissed:false};
  else if(p==='/api/chat/capabilities')data={transport:'sse',commands_version:1};
  else if(p==='/api/map/config')data={interactive:false};
  else if(p==='/api/chat/stream-trace')return route.fulfill({contentType:'text/event-stream',body:'event: end\ndata: {}\n\n'});
  else if(p.startsWith('/api/chat/commands/')){if(blocked)await blocked;data=result;}
  else if(p==='/api/conversation/history')data={history:[]};
  try{await route.fulfill({contentType:'application/json',body:JSON.stringify(data)});}catch(error){if(!blocked)throw error;}
 });
 await page.goto('https://command.test/');await page.evaluate(()=>authReady);
 return {context,page,requests,errors,result,hold(){blocked=new Promise(r=>release=r);},release(){release?.();}};
}
async function send(t){await t.page.locator('#message-input').fill('合成出行请求');await t.page.locator('.send-btn').click();await t.page.waitForFunction(()=>!_isSending);}
async function recover(t){await t.page.locator('#command-recovery-button').click();await t.page.waitForFunction(()=>!_commandRecovering);}
function finish(t,label){assert.deepEqual(t.errors,[]);checks.push(label);console.log('PASS '+label);}
(async()=>{
 fs.mkdirSync(output,{recursive:true});browser=await chromium.launch({channel:'msedge',headless:true});
 for(const width of [390,1440]){
  const t=await fixture(width);
  try{
   await send(t);
   const before=await t.page.evaluate(()=>({cid:conversationId,command:_commandClient.current(commandOwner()).commandId}));
   await recover(t);await recover(t);
   const preview=t.page.locator('#command-saved-response');
   assert.match(await preview.innerText(),/执行未确认完成/);
   assert.match(await preview.innerText(),/<img src=x onerror/);
   assert.equal(await preview.locator('img,button,a').count(),0);
   assert.equal(await t.page.evaluate(()=>window.injected),undefined);
   assert.equal(await preview.count(),1);
   assert.match(await t.page.locator('#command-recovery-text').innerText(),/不会自动重做旧请求/);
   assert.deepEqual(await t.page.evaluate(()=>({cid:conversationId,command:_commandClient.current(commandOwner()).commandId})),before);
   assert.equal(t.requests.filter(r=>r.path==='/api/chat/stream-trace').length,1);
   assert.equal(t.requests.filter(r=>r.path==='/api/conversation/history').length,0);
   assert(await t.page.locator('#command-cancel-button').isHidden());
   assert(await t.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await t.page.screenshot({path:path.join(output,`saved-${width}.png`),fullPage:true});
   finish(t,`${width}px: saved text, XSS inert, no replay/settle/history/actions, repeated GET replaces`);
   await send(t);assert(await preview.isHidden());assert.equal(await preview.textContent(),'');
   finish(t,`${width}px: new message clears saved text`);
  }finally{await t.context.close();}
 }
 for(const bad of ['verified','missingFlag','wrongConversation','object','wrongSchema','pending','noReceipt']){
  const t=await fixture();
  try{
   await send(t);await recover(t);assert(await t.page.locator('#command-saved-response').isVisible());
   if(bad==='verified')t.result.completion_verified=true;
   if(bad==='missingFlag')delete t.result.completion_verified;
   if(bad==='wrongConversation')t.result.saved_response.conversation_id='other';
   if(bad==='object')t.result.saved_response.message={text:'not text'};
   if(bad==='wrongSchema')t.result.schema_version=2;
   if(bad==='pending')t.result.status='pending';
   if(bad==='noReceipt')delete t.result.saved_response;
   await recover(t);assert(await t.page.locator('#command-saved-response').isHidden());
   assert.equal(await t.page.locator('#command-saved-response').textContent(),'');
   finish(t,`reject/clear ${bad}`);
  }finally{await t.context.close();}
 }
 for(const action of ['resetIdentityViews','startNewConversation','openConversation']){
  const t=await fixture();
  try{
   await send(t);await recover(t);
   if(action==='openConversation')await t.page.evaluate(()=>openConversation('other-synthetic'));
   else if(action==='startNewConversation')await t.page.evaluate(()=>startNewConversation());
   else await t.page.evaluate(()=>resetIdentityViews());
   assert.equal(await t.page.locator('#command-saved-response').textContent(),'');
   finish(t,`clear on ${action}`);
  }finally{await t.context.close();}
 }
 {
  const t=await fixture();
  try{
   await send(t);t.hold();await t.page.locator('#command-recovery-button').click();
   await t.page.waitForFunction(()=>_commandRecovering);
   await t.page.evaluate(()=>resetIdentityViews());t.release();
   // Let the original async request settle after abort/identity change.
   await t.page.evaluate(()=>new Promise(resolve=>setTimeout(resolve,50)));
   assert.equal(await t.page.locator('#command-saved-response').textContent(),'');
   assert(await t.page.locator('#command-recovery-status').isHidden());
   finish(t,'late response cannot cross identity reset');
  }finally{await t.context.close();}
 }
 {
  const t=await fixture();
  try{
   await send(t);
   await t.page.evaluate(()=>{
    const original=window.fetch;
    window.fetch=async(...args)=>{
     const response=await original(...args);
     if(String(args[0]).startsWith('/api/chat/commands/')){
      const decode=response.json.bind(response);
      response.json=async()=>{window.jsonWaiting=true;await new Promise(resolve=>window.releaseJson=resolve);return decode();};
     }
     return response;
    };
    window.recoveryFinished=recoverLastCommand();
   });
   await t.page.waitForFunction(()=>window.jsonWaiting===true);
   await t.page.evaluate(async()=>{resetIdentityViews();window.releaseJson();await window.recoveryFinished;});
   assert.equal(await t.page.locator('#command-saved-response').textContent(),'');
   assert(await t.page.locator('#command-recovery-status').isHidden());
   finish(t,'decoded late result rejected after identity reset (deterministic JSON gate)');
  }finally{await t.context.close();}
 }
 fs.writeFileSync(path.join(output,'result.json'),JSON.stringify({passed:true,checks,external_requests:'blocked; APIs synthetic'},null,2));
 await browser.close();
})().catch(async e=>{console.error(e);await browser?.close();process.exitCode=1;});
