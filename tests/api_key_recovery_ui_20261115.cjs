const {chromium}=require('playwright');const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const root=process.env.KEY_UI_ROOT||path.resolve(__dirname,'..');const out=path.resolve(process.argv[2]);fs.mkdirSync(out,{recursive:true});
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true});const results=[];
try{for(const mode of ['missing','configured','read_failure','save_failure','foreign_owner','provider_change','late_save']){
 const context=await browser.newContext();await context.addInitScript(mode=>{localStorage.setItem('api_key','synthetic-legacy-key');localStorage.setItem('api_provider','deepseek');if(mode==='foreign_owner')localStorage.setItem('api_key_owner','someone-else');},mode);
 const page=await context.newPage();let posts=0,held=null;const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>{const u=new URL(route.request().url());if(u.origin!=='https://key.test')return route.abort();
  if(u.pathname==='/')return route.fulfill({contentType:'text/html',body:`<!doctype html><meta charset="utf-8"><div id="api-key-modal" class="hidden"><select id="api-provider-select" onchange="onProviderChange()"><option value="deepseek">DeepSeek</option><option value="openai">OpenAI</option></select><input id="api-key-input" type="password"><input id="api-model-input"><p id="model-recommend"></p><button class="btn-save" onclick="saveApiKey()">保存</button></div><script>var sessionId='session-a',userId='user-a';function getAuthHeaders(){return {Authorization:'Bearer '+sessionId};}function showFeedbackToast(m){window.lastNotice=m;}function escapeHtml(v){return String(v);}function hideApiKeyModal(){document.getElementById('api-key-modal').classList.add('hidden');}function showAuthModal(){}</script><script src="/beta-features.js"></script>`});
  if(u.pathname==='/beta-features.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync(path.join(root,'web/beta-features.js'),'utf8')});
  if(u.pathname==='/api/settings/model'&&route.request().method()==='GET')return route.fulfill({status:mode==='read_failure'?503:200,json:mode==='read_failure'?{error:{message:'读取暂不可用'}}:{has_key:mode==='configured',provider:mode==='configured'?'deepseek':null,profiles:mode==='configured'?[{provider:'deepseek',model:'deepseek-chat',has_key:true}]:[],defaults:{deepseek:'deepseek-chat'}}});
  if(u.pathname.startsWith('/api/settings/')){posts++;if(mode==='late_save'){held=route;return;}return route.fulfill({status:mode==='save_failure'?503:200,json:mode==='save_failure'?{error:{message:'保存暂不可用'}}:{status:'saved'}});}
  return route.fulfill({json:{}});
 });
 await page.addInitScript(()=>{const original=document.addEventListener.bind(document);document.addEventListener=(name,listener,options)=>{if(name!=='DOMContentLoaded')original(name,listener,options);};});
 await page.goto('https://key.test');await page.evaluate(()=>showApiKeyModal());
 try{assert.equal(await page.evaluate(()=>localStorage.getItem('api_key')),'synthetic-legacy-key','opening settings must retain the only local copy');assert.equal(posts,0);
  if(mode==='missing'||mode==='save_failure'){
   assert.equal(await page.locator('#api-key-input').inputValue(),'synthetic-legacy-key');await page.locator('.btn-save').click();await page.waitForFunction(()=>!document.querySelector('.btn-save').disabled);
   assert.equal(posts,1);assert.equal(await page.evaluate(()=>localStorage.getItem('api_key')),mode==='save_failure'?'synthetic-legacy-key':null);
   if(mode==='save_failure')assert((await page.evaluate(()=>lastNotice)).includes('保存暂不可用'));
  }else if(mode==='provider_change'){
   await page.locator('#api-provider-select').selectOption('openai');assert.equal(await page.locator('#api-key-input').inputValue(),'');assert.equal(await page.evaluate(()=>localStorage.getItem('api_key')),'synthetic-legacy-key');
  }else if(mode==='late_save'){
   const click=page.locator('.btn-save').click();await click;await page.waitForTimeout(50);assert(held);await page.evaluate(()=>{sessionId='session-b';userId='user-b';});await held.fulfill({json:{status:'saved'}});await page.waitForFunction(()=>!document.querySelector('.btn-save').disabled);assert.equal(await page.evaluate(()=>localStorage.getItem('api_key')),'synthetic-legacy-key');assert((await page.evaluate(()=>lastNotice)).includes('账号已切换'));
  }else assert.equal(await page.locator('#api-key-input').inputValue(),'');
  assert.deepEqual(errors,[]);results.push({mode,passed:true});
 }catch(e){results.push({mode,passed:false,error:e.message});}
 await context.close();
}}finally{await browser.close();fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(results,null,2));console.log(JSON.stringify(results));}
assert(results.every(x=>x.passed));})().catch(e=>{console.error(e.message);process.exitCode=1;});
