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
   data=options.interrupted?{schema_version:1,status:'interrupted',conversation_id:options.unbound?null:result.conversation_id,archived:!options.unbound,interruption:{reason:'owner_exited',resume_mode:'new_explicit_turn',business_replayed:false}}:stopped?{schema_version:1,status:'cancelled',conversation_id:result.conversation_id}:options.pending?{schema_version:1,status:'pending',conversation_id:result.conversation_id}:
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
 for(const mode of ['bound-mobile','unbound-mobile','bound-desktop']){
  const t=await fixture({interrupted:true,unbound:mode.startsWith('unbound')});
  try{
   if(mode.endsWith('desktop'))await t.page.setViewportSize({width:1440,height:1000});
   await send(t);assert.equal(posts(t).length,1);
   await recover(t);assert.equal(posts(t).length,1);assert.equal(statusReads(t).length,1);
   assert.match(await t.page.locator('#command-recovery-text').innerText(),/上一轮服务已中断/);
   assert.match(await t.page.locator('#command-recovery-text').innerText(),/不会自动重做旧请求/);
   assert.equal(t.requests.filter(r=>r.path==='/api/conversation/history').length,0);
   assert.equal(await t.page.locator('#command-recovery-button').innerText(),'查看上一轮结果');
   assert(await t.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await t.page.screenshot({path:path.join(output,mode+'.png'),fullPage:true});
   finish(t,mode+' interruption explains saved history and explicit new request without extra POST');
  }finally{await t.context.close();}
 }
 fs.writeFileSync(path.join(output,'result.json'),JSON.stringify({passed:true,browser:'Microsoft Edge headless',checks,external_requests:'blocked; all APIs synthetic'},null,2));
 await browser.close();
})().catch(async error=>{console.error(error);await browser?.close();process.exitCode=1;});
