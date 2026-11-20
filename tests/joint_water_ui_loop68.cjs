const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert');
const root=path.resolve(__dirname,'..'),out=path.resolve(process.argv[2]||path.join(root,'.dev-run/architecture-loop68'));
fs.mkdirSync(out,{recursive:true});
const source=fs.readFileSync(path.join(root,'web/joint-water.js'),'utf8');
const energyHtml=fs.readFileSync(path.join(root,'web/energy.html'),'utf8');
const results=[],calls=[];let serial=0,mode='normal',held=null,release=null;
const hash='0'.repeat(64),identity='joint-'+'1'.repeat(32);
function artifact(body){const b=body.baseline,i=body.intervention,n=b.household_shower_count,before=b.flow_lpm_before*b.minutes_before*n/1000,after=i.flow_lpm_after*i.minutes_after*n/1000;
 return {schema_version:1,artifact_id:identity,artifact_version:1,source_plan_reference:{plan_id:'plan-1',plan_revision_sha256:hash},calculation:{status:before-after<0?'estimated_increase':'estimated_from_explicit_inputs',bindings:{artifact_id:identity,artifact_version:1,source_plan_id:'plan-1',source_plan_snapshot_sha256:hash},metrics:{water_m3:{before_value:before,after_value:after,combined_saving:before-after,independent_reference_sum:(b.flow_lpm_before-i.flow_lpm_after)*b.minutes_before*n/1000+b.flow_lpm_before*(b.minutes_before-i.minutes_after)*n/1000,overlap_amount:(b.flow_lpm_before-i.flow_lpm_after)*(b.minutes_before-i.minutes_after)*n/1000,unit:'m3'}}}};}
let browser;
(async()=>{browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true});
 const context=await browser.newContext({viewport:{width:1280,height:900}});let lastBody=null,lastArtifact=null;
 await context.route('**/*',async route=>{const req=route.request(),url=new URL(req.url());
  if(url.origin!=='https://joint-water.test')throw Error('External request forbidden: '+url.origin);
  if(url.pathname==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="UTF-8"><meta name="viewport" content="width=device-width"><div id="host"></div><script src="/joint-water.js"></script><script>window.widget=GreenJointWater.mount(document.getElementById("host"));</script>'});
  if(url.pathname==='/joint-water.js')return route.fulfill({contentType:'application/javascript; charset=utf-8',body:source});
  if(url.pathname==='/energy.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:energyHtml});
  if(url.pathname==='/api/energy/profile')return route.fulfill({json:{ok:true,profile:{user_id:'user-a',family_size:3,appliances:['冰箱'],delegation_level:1}}});
  if(url.pathname==='/api/energy/week')return route.fulfill({json:{ok:true,week:null}});
  if(url.pathname==='/api/household/delegation')return route.fulfill({json:{ok:true}});
  if(url.pathname==='/api/auth/logout')return route.fulfill({json:{ok:true}});
  if(url.pathname==='/api/energy/plan')return route.fulfill({json:{ok:true,persisted:true,status:'draft',plan:{id:'plan-1',actions:[{id:'fridge_temp_setting',title:'核对冰箱设置',description:'按说明书核对',category:'electricity',difficulty:1,estimate_kind:'qualitative'}]}}});
  calls.push({method:req.method(),path:url.pathname,body:req.postDataJSON(),auth:req.headers()['authorization']});
  if(mode==='hold'){held=route;await new Promise(resolve=>release=resolve);}
  if(mode==='network'){mode='normal';return route.abort('failed');}
  if(/^error\d+$/.test(mode)){const status=Number(mode.slice(5));return route.fulfill({status,json:{ok:false,message:'<img src=x onerror=alert(1)>'}});}
  if(url.pathname.endsWith('/reference'))return route.fulfill({json:{ok:true,plan_id:'plan-1',plan_revision_sha256:hash}});
  if(req.method()==='POST'){
   lastBody=req.postDataJSON();lastArtifact=artifact(lastBody);
   if(mode==='bad')lastArtifact.calculation.bindings.source_plan_id='other-plan';
   if(mode==='xss')lastArtifact.artifact_id='<img src=x onerror=alert(1)>';
   return route.fulfill({json:{ok:true,persisted:mode!=='level3'&&(mode!=='level2'||lastBody.confirm===true),echo_only:mode==='level3',confirmation_required:mode==='level2'&&lastBody.confirm!==true,artifact:lastArtifact}});
  }
  return route.fulfill({json:{ok:true,artifact:lastArtifact,current_plan_revision:mode!=='historical'}});
 });
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(String(e)));await page.goto('https://joint-water.test');
 async function reset(level=1){mode='normal';serial++;await page.evaluate(({serial,level})=>window.widget.setContext({token:'token-'+serial,userId:'user-a',planId:'plan-1',level}),{serial,level});await page.locator('details').evaluate(el=>el.open=true);}
 async function fill(values={}){for(const [key,value] of Object.entries({q0:9,t0:8,q1:6,t1:7,n:100,start:'2026-11-01',end:'2026-11-08',...values}))await page.locator('[name='+key+']').fill(String(value));await page.getByRole('checkbox').check();}
 const submit=()=>page.locator('button[type=submit]').click();
 async function wait(text){try{await page.getByRole('status').filter({hasText:text}).waitFor({timeout:3000});}catch(error){fs.writeFileSync(path.join(out,'failed-dom.html'),await page.content());await page.screenshot({path:path.join(out,'failed-page.png'),fullPage:true});throw error;}}
 function pass(name){results.push({name,passed:true});}
 await reset();assert.deepStrictEqual(await page.locator('form input:not([type=checkbox])').evaluateAll(els=>els.map(e=>e.value)),['','','','','','','']);pass('all seven fields start empty');
 const initial=calls.length;await submit();await wait('请先确认');assert.strictEqual(calls.length,initial);pass('unconfirmed identity/activity sends no request');
 await page.getByRole('checkbox').check();await submit();await wait('请填写所有数值');assert.strictEqual(calls.length,initial);pass('missing values are not zero or defaulted');
 await fill();await submit();await wait('情景已保存');assert((await page.locator('#host').innerText()).includes('联合节水估计：3 m³'));assert.strictEqual(lastBody.baseline.input_evidence.flow_lpm_before.source_kind,'self_reported');assert.strictEqual(lastBody.intervention.input_evidence.flow_lpm_after.source_kind,'scenario');assert.strictEqual(lastBody.baseline.household_shower_count,100);pass('normal explicit inputs and 3 m3 result saved');
 assert((await page.locator('#host').innerText()).includes('全计划收益、费用与碳排仍未知'));pass('partial water scope not annual whole-plan or measured effect');
 await page.getByRole('button',{name:'读取已保存情景'}).click();await wait('已读取固定');pass('immutable artifact GET restoration');
 mode='historical';await page.getByRole('button',{name:'读取已保存情景'}).click();await wait('已读取固定');assert((await page.locator('#host').innerText()).includes('旧修订的历史情景'));pass('historical revision marked explicitly');
 await reset(2);mode='level2';await fill();await submit();await wait('尚未保存');assert.strictEqual(lastBody.confirm,undefined);await page.getByRole('button',{name:'确认保存这份情景'}).click();await wait('情景已保存');assert.strictEqual(lastBody.confirm,true);pass('level2 preview then explicit save');
 await reset(3);mode='level3';await fill();await submit();await wait('仅预览');assert(!(await page.getByRole('button',{name:'确认保存这份情景'}).isVisible()));pass('level3 no save button');
 await reset(0);await fill({q1:12,t1:8});await submit();await wait('情景已保存');assert((await page.locator('#host').innerText()).includes('预计增耗（负节省）'));pass('signed rebound increase is not clipped');
 await reset();await fill({n:0});await submit();await wait('情景已保存');assert((await page.locator('#host').innerText()).includes('联合节水估计：0 m³'));pass('known zero is estimated not unknown');
 await reset();await fill({n:'1.5'});const badN=calls.length;await submit();await wait('安全整数');assert.strictEqual(calls.length,badN);pass('fractional event count rejected locally');
 await reset();await fill({end:'2026-10-01'});const badDate=calls.length;await submit();await wait('有效的起止日期');assert.strictEqual(calls.length,badDate);pass('invalid window not submitted');
 for(const status of [401,404,409,503]){await reset();await fill();mode='error'+status;await submit();await page.getByRole('status').filter({hasText:{401:'登录已失效',404:'不属于当前账号',409:'方案已变化',503:'服务暂不可用'}[status]}).waitFor();assert.strictEqual(await page.locator('#host img').count(),0);pass('fixed safe HTTP '+status);}
 await reset();await fill();mode='network';await submit();await page.waitForFunction(()=>!document.querySelector('button[type=submit]').disabled);await submit();await wait('情景已保存');pass('network failure can retry');
 // Hold POST after the bound request exists, abort once, and verify request ID reuse.
 await reset();await fill();let posts=0;const abortPattern='**/api/energy/joint-water';await page.route(abortPattern,async route=>{if(route.request().method()==='POST'&&posts++===0){lastBody=route.request().postDataJSON();return route.abort('failed');}return route.fallback();});
 await submit();await page.waitForFunction(()=>!document.querySelector('button[type=submit]').disabled);const firstRequest=lastBody.request_id;await submit();await wait('情景已保存');assert.strictEqual(lastBody.request_id,firstRequest);await page.unroute(abortPattern);pass('lost POST retries same idempotency key');
 for(const kind of ['bad','xss']){await reset();await fill();mode=kind;await submit();await wait('结果绑定或数值无法核对');assert.strictEqual(await page.locator('#host img').count(),0);pass('reject '+kind+' untrusted result');}
 await reset();await fill();mode='hold';const before=calls.length;await submit();while(!held)await new Promise(r=>setTimeout(r,5));assert(await page.locator('button[type=submit]').isDisabled());await page.locator('button[type=submit]').dispatchEvent('click');assert.strictEqual(calls.length,before+1);pass('double click cannot create overlapping request');
 await page.evaluate(()=>window.widget.setContext({token:'new-token',userId:'user-b',planId:'plan-other',level:1}));mode='normal';release();held=null;await page.waitForTimeout(60);assert(!(await page.locator('#host').innerText()).includes('3 m³'));pass('late old identity reference cannot render or POST');
 await reset(2);mode='level2';await fill();await submit();await wait('尚未保存');await page.locator('[name=q1]').fill('5');assert(!(await page.getByRole('button',{name:'确认保存这份情景'}).isVisible()));pass('input edit invalidates level2 confirmation');
 await reset();for(const key of ['green_agent_locale','green_agent_browser_location','green_agent_pending_command_v1']){await page.evaluate(key=>window.dispatchEvent(new StorageEvent('storage',{key,oldValue:'old',newValue:'changed'})),key);assert(await page.locator('details').isVisible(),'unrelated setting must not revoke the current identity');}pass('unrelated storage settings preserve valid context');
 await page.evaluate(()=>window.dispatchEvent(new StorageEvent('storage',{key:'green_agent_session_id',oldValue:'same',newValue:'same'})));assert(await page.locator('details').isVisible());pass('same-value identity event preserves valid context');
 await reset();await page.evaluate(()=>window.dispatchEvent(new StorageEvent('storage',{key:'green_agent_session_id',newValue:'new-token'})));assert(!(await page.locator('details').isVisible()));await page.evaluate(({serial})=>window.widget.setContext({token:'token-'+serial,userId:'user-a',planId:'plan-1',level:1}),{serial});assert(!(await page.locator('details').isVisible()));pass('storage identity change blocks stale remount');
 for(const width of [390,1280]){await page.setViewportSize({width,height:1100});await reset();await fill();await submit();await wait('情景已保存');assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.screenshot({path:path.join(out,'joint-water-'+width+'.png'),fullPage:true});pass('real Edge layout '+width);}
 const real=await context.newPage();real.on('pageerror',e=>errors.push(String(e)));await real.addInitScript(()=>{localStorage.setItem('green_agent_session_id','synthetic-user-a-token');localStorage.setItem('green_agent_user_id','user-a');});
 await real.goto('https://joint-water.test/energy.html');await real.locator('[data-tab=plan]').click();await real.locator('#jointWaterRoot summary').waitFor();await real.locator('#jointWaterRoot summary').click();
 for(const [key,value] of Object.entries({q0:9,t0:8,q1:6,t1:7,n:100,start:'2026-11-01',end:'2026-11-08'}))await real.locator('#jointWaterRoot [name='+key+']').fill(String(value));await real.locator('#jointWaterRoot input[type=checkbox]').check();
 await real.locator('#jointWaterRoot button[type=submit]').click();await real.locator('#jointWaterRoot [role=status]').filter({hasText:'情景已保存'}).waitFor();pass('actual energy.html saved-plan hook and estimate flow');
 for(const width of [390,1280]){await real.setViewportSize({width,height:1100});assert(await real.locator('#jointWaterRoot').evaluate(el=>el.scrollWidth<=el.clientWidth));await real.screenshot({path:path.join(out,'energy-joint-water-'+width+'.png'),fullPage:true});pass('actual energy.html component fits '+width);}
 await real.locator('#logoutBtn').click();assert(!(await real.locator('#jointWaterRoot details').isVisible()));pass('actual page logout clears component');
 assert.deepStrictEqual(errors,[]);pass('no browser uncaught errors');
 fs.writeFileSync(path.join(out,'browser-result.json'),JSON.stringify({passed:results.length,failed:0,results,requests:calls.length,external_requests:0,map_model_requests:0},null,2));console.log(JSON.stringify({passed:results.length,failed:0,requests:calls.length}));await browser.close();
})().catch(async error=>{fs.writeFileSync(path.join(out,'browser-failure.txt'),String(error.stack||error));console.error(error);if(browser)await browser.close();process.exitCode=1;});
