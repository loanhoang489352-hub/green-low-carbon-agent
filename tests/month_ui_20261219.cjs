/* Real components, isolated data and no model, account or map requests. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
  for (const width of [390,1280]) {
   const page=await browser.newPage({viewport:{width,height:860}}), errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   await page.route('**/*',r=>r.abort());
   await page.setContent('<meta charset="utf-8"><style>body{font:14px system-ui;color:#183c31;margin:16px}main{max-width:680px;margin:auto}section{margin-bottom:18px}</style><main><section class="energy-card"></section><section class="itinerary-card"></section><section id="plan"></section></main>');
   for(const file of ['chat-experience.css','trip-choice.css','codex-ui.css']) await page.addStyleTag({path:'web/'+file});
   for(const file of ['energy-card.js','travel-map.js','theory-showcase.js']) await page.addScriptTag({path:'web/'+file});
   await page.evaluate(()=>{
    window.events=[];
    window.submitPlanAction=(_,payload)=>events.push(payload);
    const actions=['洗衣机满载运行','调整照明','少开空房的灯'].map((title,i)=>({title,id:'a'+i,fit_reason:'可利用现有设备。'}));
    window.plan={schema_version:1,plan_stage:'draft',plan_id:'synthetic',title:'家庭节能草稿',variants:{
       recommended:{title:'推荐',actions},money:{title:'省钱',actions:[actions[1]]}}};
    mountEnergyCard(document.querySelector('.energy-card'),{energy:window.plan});
    const day={day:1,city:'杭州',requested_places:['西湖','博物馆'],places:[
     {name:'西湖',place_index:1,selection_status:'user_confirmed',lng:120.15,lat:30.25},
     {name:'博物馆',place_index:2,candidate_alternatives:[
       {name:'杭州博物馆',id:'a',address:'上城区',lng:120.16,lat:30.25},
       {name:'浙江省博物馆',id:'b',address:'西湖区',lng:120.14,lat:30.26}]}]};
    mountItineraryCard(document.querySelector('.itinerary-card'),{itinerary:{schema_version:1,
      task_id:'task',task_version:2,choice_stage:'stop',choice_progress:{confirmed:1,total:2,remaining:1},days:[day]}});
    const card=TheoryShowcase.mount(document.querySelector('#plan'),{execution_plan:{
     steps:[{title:'整理需求',status:'done'},{title:'核对路线',status:'running'},
       {title:'选择地点',status:'waiting_user'},{title:'核验时效'}]},reflexion:{},belief_projection:{}},{});
    card.openStudioTab('plan');
   });
   assert.deepEqual(await page.locator('.thx-plan-badge').allTextContents(),['已完成','进行中','等你确认','待核对']);
   assert.match(await page.locator('.thx-reflex-bar').textContent(),/仍需核对/);
   assert.doesNotMatch(await page.locator('body').textContent(),/论文创新|所有行动均通过/);
   assert.equal(await page.locator('.energy-card-actions li:visible').count(),1);
   assert.equal(await page.locator('.ga-stop-progress progress').getAttribute('value'),'1');
   assert.match(await page.locator('.ga-stop-progress').innerText(),/还需选 1 站/);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await page.screenshot({path:path.join(process.env.STARTUP_EVIDENCE,'month-'+width+'.png'),fullPage:true});
   await page.locator('[data-variant=money]').click();
   await page.locator('.energy-confirm-btn').click();
   assert.deepEqual(await page.evaluate(()=>window.events),[]);
   assert.equal(await page.locator('[data-variant=recommended]').getAttribute('aria-selected'),'true');
   await page.locator('.energy-confirm-btn').click();
   assert.deepEqual(await page.evaluate(()=>window.events),[{type:'energy_confirm',plan_id:'synthetic'}]);
   await page.evaluate(()=>mountEnergyCard(document.querySelector('.energy-card'),{energy:{...window.plan,can_confirm:false}}));
   assert.equal(await page.locator('.energy-confirm-btn').count(),0);
   assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log('PASS: 390 and 1280, action identity, preview, trip progress, truthful states');
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
