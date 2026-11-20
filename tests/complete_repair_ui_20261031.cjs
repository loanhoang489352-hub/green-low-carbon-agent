const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const root=path.resolve(process.env.COMPLETE_UI_ROOT||path.join(__dirname,'..'));
const run=path.resolve(process.env.COMPLETE_UI_RUN||path.join(__dirname,'../.dev-run/agent-complete-20261031'));
const data=JSON.parse(fs.readFileSync(path.join(run,'display-fixtures.json'),'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage(),errors=[];
  await context.addInitScript(()=>{localStorage.setItem('green_agent_session_id','synthetic-token');localStorage.setItem('green_agent_user_id','synthetic-a');localStorage.setItem('green_agent_account_id','synthetic-account');});
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
   const u=new URL(route.request().url());if(u.origin!=='https://green.test')return route.abort();
   if(!u.pathname.startsWith('/api/')){const file=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
   if(u.pathname==='/api/staticmap')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500" fill="#edf5f1"/><text x="20" y="30">合成底图 · 展示实际公开路线几何</text></svg>'});
   let response={};
   if(u.pathname==='/api/auth/check')response={valid:true,user_id:'synthetic-a',username:'合成体验验收'};
   if(u.pathname==='/api/map/config')response={interactive:false};
   if(u.pathname==='/api/conversation/history')response={history:[{role:'assistant',content:'历史家庭方案',metadata:{presentation:{schema_version:1,tool_result:data.energy_comfort}}}]};
   return route.fulfill({contentType:'application/json',body:JSON.stringify(response)});
  });
  await page.goto('https://green.test/');await page.getByText('合成体验验收',{exact:true}).waitFor({state:'attached'});
  await page.evaluate(view=>addMessage('assistant','合成家庭规划结果',[],[],[],view),data.energy_comfort);
  const card=page.locator('.energy-card');assert.equal(await card.getByRole('tab').count(),4);
  assert.match(await card.getByRole('tab',{selected:true}).innerText(),/本次推荐/);
  assert.equal(await card.locator('details[open]').count(),0);
  const initial=await card.locator('.energy-card-actions strong').allTextContents();
  assert(initial.length>0&&initial.length<=3);
  await card.getByRole('tab',{name:'省钱优先',exact:true}).click();
  assert.match(await card.locator('.energy-card-panel h4').innerText(),/省钱/);
  await card.getByRole('tab',{name:'省钱优先',exact:true}).press('ArrowLeft');
  assert.match(await card.getByRole('tab',{selected:true}).innerText(),/少折腾/);
  await card.getByRole('tab',{name:'本次推荐',exact:true}).click();
  await card.locator('summary').first().click();assert.match(await card.innerText(),/来源：/);
  await card.locator('summary').first().click();
  await page.evaluate(()=>{window.submitPlanAction=(message,action)=>window.lastChoice={message,action};});
  await page.evaluate(view=>addMessage('assistant','公开地点存在同名或分馆，请选择',[],[],[],view),data.travel_pending);
  const travel=page.locator('.itinerary-card').last();
  assert(await travel.locator('.itinerary-candidate').count()>=2);
  await travel.locator('.itinerary-candidate').first().click();
  const choice=await page.evaluate(()=>window.lastChoice);
  assert.equal(choice.action.task_id,data.travel_pending.itinerary.task_id);
  assert.equal(choice.action.task_version,data.travel_pending.itinerary.task_version);
  assert.equal(choice.action.type,'travel_place');assert(!choice.message.includes(choice.action.task_id));
  await page.evaluate(view=>addMessage('assistant','确认后已取得真实路段',[],[],[],view),data.travel_final);
  const resolved=page.locator('.itinerary-card').last();
  assert.equal(await resolved.locator('.svg-markers circle').count(),2);
  assert.equal(await resolved.locator('.itinerary-option:visible').count(),1);
  for(const [width,height]of [[320,700],[390,844],[1280,960]]){
   await page.setViewportSize({width,height});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await card.scrollIntoViewIfNeeded();await card.getByRole('tab',{name:'本次推荐',exact:true}).scrollIntoViewIfNeeded();
   fs.mkdirSync(path.join(run,'ui'),{recursive:true});await page.screenshot({path:path.join(run,'ui',`energy-${width}.png`)});
   await resolved.locator('.itinerary-route-switch').first().scrollIntoViewIfNeeded();await page.screenshot({path:path.join(run,'ui',`travel-${width}.png`)});
  }
  const malicious=structuredClone(data.energy_comfort);malicious.energy.variants.recommended.rationale='<img src=x onerror="window.bad=1">';
  await page.evaluate(view=>addMessage('assistant','安全渲染检查',[],[],[],view),malicious);
  assert.equal(await page.locator('.energy-card img[onerror]').count(),0);assert.equal(await page.evaluate(()=>window.bad),undefined);
  await page.evaluate(()=>openConversation('synthetic-energy-history'));
  assert.equal(await page.locator('.energy-card').count(),1);
  assert.match(await page.locator('.energy-card').innerText(),/保持舒适/);
  assert.deepEqual(errors,[]);
  const result={passed:true,browser:'Microsoft Edge headless',viewports:[320,390,1280],data:'real provider outputs from public synthetic tasks; APIs now fixtures; external blocked',checks:['energy card tabs','keyboard','sources collapsed','candidate action binding','resolved real geometry','mobile reflow','XSS escaped','energy history restored']};
  fs.writeFileSync(path.join(run,'ui/result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
