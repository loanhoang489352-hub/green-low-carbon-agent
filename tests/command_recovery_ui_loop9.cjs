const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(process.env.COMMAND_UI_ROOT||path.join(__dirname,'..'));
const output=path.resolve(process.env.COMMAND_UI_OUTPUT||path.join(root,'.dev-run/architecture-loop9/ui'));
const gate=()=>{let resolve;return {promise:new Promise(done=>resolve=done),get resolve(){return resolve;}};};
const checks=[];
let browser;
const view={request_kind:'itinerary',itinerary:{schema_version:1,task_id:'synthetic-task',task_version:1,
 days:[{day:1,city:'杭州',places:[{id:'a',name:'西湖',lng:120.15,lat:30.25,status:'verified',coordinate_system:'gcj02'},
 {id:'b',name:'断桥',lng:120.16,lat:30.26,status:'verified',coordinate_system:'gcj02'}],legs:[]}],
 coverage:{places_verified:2,legs_verified:0,partial:true},missing_fields:['departure','hotel']}};
async function fixture(options={}){
 const context=await browser.newContext({viewport:{width:390,height:844}});
 await context.addInitScript(()=>{
  localStorage.setItem('green_agent_session_id','synthetic-token');
  localStorage.setItem('green_agent_account_id','synthetic-account');localStorage.setItem('green_agent_user_id','synthetic-user');
 });
 const page=await context.newPage(),requests=[],errors=[],commands=new Map();
 let attempts=0,work=0,reads=0,expired=false,readGate=null,caps=0,stopped=false;
 const jobGate=options.holdJob?gate():null;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.origin!=='https://command.test')return route.abort();
  if(!p.startsWith('/api/')){const file=path.join(root,'web',p==='/'?'index.html':path.basename(p));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
  const body=req.method()==='POST'?req.postDataJSON():null;
  requests.push({path:p,method:req.method(),body});
  let data={};
  if(p==='/api/auth/check')data={valid:true,username:'合成用户',user_id:'synthetic-user'};
  else if(p==='/api/auth/login')data={status:'success',session_id:'synthetic-renewed',account_id:options.different?'other-account':'synthetic-account',
   user_id:options.different?'other-user':'synthetic-user',username:'已重新登录',first_login:false};
  else if(p==='/api/onboarding/status')data={completed:true,dismissed:false};
  else if(p==='/api/chat/capabilities'){caps++;data={transport:options.transport||'sse',...(options.legacy||options.rollback&&caps>1?{}:{commands_version:1})};}
  else if(p==='/api/map/config')data={interactive:false};
  else if(p==='/api/staticmap')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#edf5f1"/></svg>'});
  else if(p==='/api/chat/stream-trace'||p==='/api/chat/jobs'){
   attempts++;
   const id=body.command_id||'legacy-'+attempts;
   let result=commands.get(id);
   if(!result){work++;result={message:'已保存的合成回答',conversation_id:'saved-'+work,tool_result:view,
    personalization:{command:{command_id:id,replayed:options.savedTrace||attempts>1}},
    ...(options.savedTrace?{trace:[{id:0,step:'tool',label:'原回执中的地点核验',status:'done',duration_ms:12,timing_kind:'span'}]}:{})};commands.set(id,result);}
   if(p==='/api/chat/jobs'){
    if(options.lostPost&&attempts===1)return route.abort('failed');
    data={job_id:'synthetic-job-1234567890',status:'running'};
   }else if(attempts===1&&!options.normal&&!options.legacy){return route.fulfill({contentType:'text/event-stream',body:(options.disconnectedWithStep?
    'event: trace\ndata: '+JSON.stringify({id:0,step:'tool',label:'已记录的合成核验',status:'done',duration_ms:12,timing_kind:'span'})+'\n\n':'')+'event: end\ndata: {}\n\n'});}
   else return route.fulfill({contentType:'text/event-stream',body:'event: done\ndata: '+JSON.stringify(result)+'\n\n'});
  }else if(p.startsWith('/api/chat/jobs/')){
   if(p.endsWith('/cancel')){stopped=true;return route.fulfill({contentType:'application/json',body:'{"status":"cancelled"}'});}
   if(options.expire&&!expired){expired=true;return route.fulfill({status:401,contentType:'application/json',body:'{}'});}
   if(jobGate){await jobGate.promise;try{return await route.fulfill({status:404,contentType:'application/json',body:'{}'});}catch(_){return;}}
   return route.fulfill({status:404,contentType:'application/json',body:'{}'});
  }else if(p.startsWith('/api/chat/commands/')){
   reads++;const result=commands.get(p.split('/').at(-1));
   if(readGate){try{await readGate.promise;}catch(_){} }
   if(options.rollback||options.notFound&&reads===1||!result)return route.fulfill({status:404,contentType:'application/json',body:'{}'});
   data=stopped?{schema_version:1,status:'cancelled',conversation_id:result.conversation_id}:options.pending?{schema_version:1,status:'pending',conversation_id:result.conversation_id}:
    {schema_version:1,status:'done',conversation_id:result.conversation_id,result};
  }else if(p==='/api/conversation/history'){
   const record=[...commands.values()].find(r=>r.conversation_id===body.conversation_id);
   data={history:record?[{role:'user',content:'原始合成请求'},{role:'assistant',content:record.message,
    metadata:{presentation:{schema_version:1,tool_result:view}}}]:[{role:'assistant',content:'独立历史消息'}]};
  }
  try{return await route.fulfill({contentType:'application/json',body:JSON.stringify(data)});}catch(error){if(!readGate)throw error;}
 });
 await page.goto('https://command.test/');await page.evaluate(()=>authReady);
 return {page,context,requests,errors,commands,work:()=>work,hold:()=>readGate=gate(),releaseJob:()=>jobGate?.resolve()};
}
const posts=t=>t.requests.filter(r=>['/api/chat/stream-trace','/api/chat/jobs'].includes(r.path)&&r.method==='POST');
const statusReads=t=>t.requests.filter(r=>r.path.startsWith('/api/chat/commands/'));
async function send(t,message='杭州一日游'){
 await t.page.locator('#message-input').fill(message);await t.page.locator('.send-btn').click();await t.page.waitForFunction(()=>!_isSending);
}
async function recover(t){await t.page.locator('#command-recovery-button').click();await t.page.waitForFunction(()=>!_commandRecovering);}
async function login(t){
 await t.page.evaluate(()=>showAuthModal('login'));
 await t.page.locator('#login-username').fill('synthetic');await t.page.locator('#login-password').fill('synthetic-password');
 await t.page.locator('#login-submit').click();await t.page.waitForFunction(()=>sessionId==='synthetic-renewed');
}
function finish(t,label){assert.deepEqual(t.errors,[]);checks.push(label);console.log('PASS '+label);}
(async()=>{
 fs.mkdirSync(output,{recursive:true});browser=await chromium.launch({channel:'msedge',headless:true});
 for(const mode of ['sse','lost-post','expired-job']){
  const t=await fixture({transport:mode==='sse'?'sse':'polling',lostPost:mode==='lost-post'});
  try{
   await send(t);assert.equal(posts(t).length,1);assert.match(posts(t)[0].body.command_id,/^[a-f0-9]{32}$/);
   assert.equal(await t.page.locator('.trace-panel.live').count(),0,'empty live progress must not outlive a disconnected request');
   assert(await t.page.locator('#command-recovery-status').isVisible());
   await recover(t);assert.equal(posts(t).length,1);assert.equal(statusReads(t).length,1);
   assert.equal(await t.page.locator('#chat-container .message.user').count(),1);assert.equal(await t.page.locator('#chat-container .message.assistant').count(),1);
   assert.match(await t.page.locator('#chat-container').innerText(),/已保存的合成回答/);
   assert.equal(await t.page.locator('.itinerary-card').count(),1);
   assert.equal(await t.page.locator('.svg-markers circle').count(),2);
   assert.equal(await t.page.evaluate(()=>sessionStorage.getItem(ChatCommands.storageKey)),null);
   finish(t,mode+' failure recovers original history/map without another chat POST');
  }finally{await t.context.close();}
 }
 let t=await fixture();
 try{
  await send(t,'仅用于本页的合成草稿');const stored=await t.page.evaluate(()=>sessionStorage.getItem(ChatCommands.storageKey));
  assert(!stored.includes('合成草稿'));assert.deepEqual(Object.keys(JSON.parse(stored)).sort(),['command_id','owner_id','schema_version']);
  await t.page.reload();await t.page.evaluate(()=>authReady);
  assert.equal(await t.page.evaluate(()=>conversationId),null);assert.equal(posts(t).length,1);assert.equal(statusReads(t).length,0);
  assert.equal(t.requests.filter(r=>r.path==='/api/conversation/history').length,0);
  await recover(t);assert.equal(posts(t).length,1);finish(t,'reload stays blank; only minimal owner/ID persists and explicit GET restores history');
 }finally{await t.context.close();}
 t=await fixture({notFound:true});
 try{
  const action={type:'travel_place',task_id:'task-a',task_version:3,day:1,place_index:1,poi_id:'original-poi'};
  await t.page.evaluate(action=>{conversationId='owned-original';_forceNewConversation=false;window.readBrowserLocation=()=>({lat:30,lng:120,source:'browser'});return submitPlanAction('确认合成地点',action);},action);
  await t.page.waitForFunction(()=>!_isSending);const first=posts(t)[0].body;
  await t.page.evaluate(()=>{window.readBrowserLocation=()=>({lat:99,lng:99,source:'browser'});});
  await recover(t);assert.equal(posts(t).length,1);assert.equal(await t.page.locator('#command-recovery-button').innerText(),'重试本轮');
  await t.page.locator('#command-recovery-button').click();await t.page.waitForFunction(()=>!_isSending);
  assert.equal(posts(t).length,2);assert.deepEqual(posts(t)[1].body,first);assert.equal(t.work(),1);
  finish(t,'explicit retry reuses exact command ID, POI action, conversation and original location');
 }finally{await t.context.close();}
 t=await fixture({pending:true});
 try{
  await send(t);await recover(t);await recover(t);assert.equal(posts(t).length,1);assert.equal(statusReads(t).length,2);
  assert.match(await t.page.locator('#command-recovery-text').innerText(),/尚未取得完成回执/);
  for(const width of [320,390,1280]){await t.page.setViewportSize({width,height:844});assert(await t.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await t.page.screenshot({path:path.join(output,`pending-${width}.png`)});}
  finish(t,'unfinished run is not called active or resubmitted; recovery banner fits 320/390/1280');
 }finally{await t.context.close();}
 for(const different of [false,true]){
  t=await fixture({transport:'polling',expire:true,different});
  try{
   await send(t);assert.equal(await t.page.evaluate(()=>sessionId),null);assert.equal(posts(t).length,1);
   await login(t);assert.equal(posts(t).length,1);
   if(different){assert.equal(await t.page.locator('#command-recovery-status').isVisible(),false);assert.equal(await t.page.locator('#message-input').inputValue(),'');
    assert.equal(await t.page.evaluate(()=>sessionStorage.getItem(ChatCommands.storageKey)),null);
   }else{await recover(t);assert.match(await t.page.locator('#chat-container').innerText(),/已保存的合成回答/);assert.equal(posts(t).length,1);}
   finish(t,different?'other-account login discards prior command/body':'same-account 401 renewal recovers by GET, never resends automatically');
  }finally{await t.context.close();}
 }
 for(const selectHistory of [false,true]){
  t=await fixture();let pending;
  try{
   await send(t);pending=t.hold();await t.page.locator('#command-recovery-button').click();await t.page.waitForFunction(()=>_commandRecovering);
   if(selectHistory)await t.page.evaluate(()=>openConversation('different-history'));else await t.page.evaluate(()=>startNewConversation());
   pending.resolve();await t.page.waitForFunction(()=>!_commandRecovering);
   if(selectHistory){assert.equal(await t.page.evaluate(()=>conversationId),'different-history');assert.match(await t.page.locator('#chat-container').innerText(),/独立历史消息/);}
   else{assert.equal(await t.page.evaluate(()=>conversationId),null);assert.equal(await t.page.locator('#chat-container .message').count(),0);}
   assert(!await t.page.locator('#chat-container').innerText().then(s=>s.includes('已保存的合成回答')));
   finish(t,selectHistory?'manual history invalidates late recovery':'new conversation invalidates late recovery');
  }finally{pending?.resolve();await t.context.close();}
 }
 t=await fixture({legacy:true});
 try{await send(t);assert.equal(posts(t)[0].body.command_id,undefined);assert.equal(await t.page.locator('#command-recovery-status').isVisible(),false);
  finish(t,'old capability response preserves legacy send behavior');
 }finally{await t.context.close();}
 t=await fixture({rollback:true});
 try{
  await send(t);await recover(t);await recover(t);
  assert.equal(posts(t).length,1);assert.equal(await t.page.locator('#command-recovery-button').innerText(),'查看上一轮结果');
  assert.match(await t.page.locator('#command-recovery-text').innerText(),/不支持恢复/);
  finish(t,'capability downgrade forbids replay POST even when original body remains in RAM');
 }finally{await t.context.close();}
 t=await fixture({transport:'polling',holdJob:true});
 try{
  await t.page.locator('#message-input').fill('合成停止请求');await t.page.locator('.send-btn').click();
  await t.page.waitForFunction(()=>_activeJobId!==null);await t.page.locator('#stop-btn').click();await t.page.waitForFunction(()=>!_isSending);
  const deadline=Date.now()+3000;while(!t.requests.some(r=>r.path.endsWith('/cancel'))){assert(Date.now()<deadline);await new Promise(resolve=>setTimeout(resolve,10));}
  await recover(t);assert.equal(posts(t).length,1);
  assert.match(await t.page.locator('#command-recovery-text').innerText(),/未完成或结果已不可恢复/);
  finish(t,'stopped command is checked read-only and never resumed as fresh work');
 }finally{t.releaseJob();await t.context.close();}
 t=await fixture({normal:true,savedTrace:true});
 try{
  await send(t);assert.equal(await t.page.locator('.trace-panel.live').count(),0);
  await t.page.locator('.trace-panel summary').click();
  assert.match(await t.page.locator('.trace-panel').innerText(),/原回执中的地点核验/);
  finish(t,'saved static trace remains visible when replay produces no new live spans');
 }finally{await t.context.close();}
 t=await fixture({disconnectedWithStep:true});
 try{
  await send(t);const panel=t.page.locator('.trace-panel.live');
  assert.match(await panel.locator('summary').innerText(),/连接已结束/);assert.equal(await panel.getAttribute('open'),null);
  assert.match(await panel.textContent(),/已记录的合成核验/);
  finish(t,'real observed trace closes honestly after disconnection instead of remaining live');
 }finally{await t.context.close();}
 fs.writeFileSync(path.join(output,'result.json'),JSON.stringify({passed:true,browser:'Microsoft Edge headless',checks,external_requests:'blocked; all APIs synthetic'},null,2));
 await browser.close();
})().catch(async error=>{console.error(error);await browser?.close();process.exitCode=1;});
