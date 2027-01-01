const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  for(const width of [360,390,1280,1440]){
   const page=await browser.newPage({viewport:{width,height:750}});
   await page.setContent('<meta charset="utf-8"><style>body{font-family:Microsoft YaHei;margin:20px;color:#174032}.itinerary-card{background:#f6faf8;border:1px solid #cee6d7;border-radius:16px}</style><section></section>');
   await page.addStyleTag({path:'web/trip-choice.css'});
   await page.addScriptTag({path:'web/travel-map.js'});
   await page.evaluate(()=>{
    window.submitPlanAction=(_,x)=>window.picked=x;
    const day={day:1,city:'杭州',requested_places:['西湖','博物馆'],places:[
      {name:'西湖',place_index:1,selection_status:'user_confirmed',lng:120.15,lat:30.25},
      {name:'博物馆',place_index:2,candidate_alternatives:[
      {name:'杭州博物馆',id:'a',address:'上城区 · 粮道山',lng:120.16,lat:30.25},
      {name:'浙江省博物馆',id:'b',address:'西湖区 · 孤山路',lng:120.14,lat:30.26}]}]};
    mountItineraryCard(document.querySelector('section'),{itinerary:{schema_version:1,task_id:'task',task_version:2,choice_stage:'stop',days:[day]}});
   });
   assert.equal(await page.locator('.itinerary-candidate').count(),2);
   assert.equal(await page.locator('.itinerary-map,.itinerary-tabs,.itinerary-hotel-form').count(),0);
   assert.match(await page.locator('section').innerText(),/直线约/);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.locator('section').screenshot({path:path.resolve('.dev-run','choice-'+width+'.png')});
   await page.locator('.itinerary-candidate').nth(1).press('Enter');
   assert.equal(await page.evaluate(()=>window.picked.poi_id),'b');
   await page.addStyleTag({path:'web/chat-experience.css'});
   await page.evaluate(()=>{
     document.querySelector('section').remove();
     const card=window.tripStyleSelector({trip_styles:[
      {name:'生态自然轻旅行',reason:'符合本次提到的偏好',benefit:'留足休息时间，每天尽量安排一到两站',outline:'第1天 湖畔或城市公园 · 第2天 湿地或植物园'},
      {name:'人文历史深度游',benefit:'同片区场馆串联，提醒核对闭馆日和预约',outline:'第1天 博物馆与周边街区 · 第2天 古迹与名人故居'},
      {name:'低碳高效城市游',benefit:'每天集中一个片区，优先少绕行、少换乘',outline:'第1天 中心城区步行圈 · 第2天 轨道沿线景点'}],offer_budget:true},answer=>window.answer=answer);
     card.className='travel-inline-card';document.body.append(card);
   });
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.locator('input[name=theme]').nth(1).press('Space');
   await page.locator('input[type=number]').fill('380');
   await page.locator('.travel-inline-card').screenshot({path:path.resolve('.dev-run','themes-'+width+'.png')});
   await page.locator('button[type=submit]').press('Enter');
   assert.equal(await page.evaluate(()=>window.answer),'我选人文历史深度游，每晚预算380元');
   await page.evaluate(()=>{
     document.querySelector('.travel-inline-card').remove();
     const host=document.createElement('section');document.body.append(host);
     mountItineraryCard(host,{itinerary:{schema_version:1,task_id:'task',task_version:3,choice_stage:'hotel',hotel_choice_required:true,nightly_limit:380,
       hotels:[{name:'合成酒店甲',id:'h1',status:'verified'},{name:'合成酒店乙',id:'h2',status:'verified'}],
       days:[{day:1,city:'杭州',requested_places:['西湖'],places:[{name:'西湖',place_index:1,selection_status:'user_confirmed',lng:120.15,lat:30.25}]}]}});
   });
   await page.locator('.night-rate input').first().fill('410');
   await page.locator('input[type=checkbox]').check();
   assert.equal(await page.locator('.itinerary-hotel-choice:visible').count(),0);
   await page.locator('input[type=checkbox]').uncheck();
   await page.locator('.night-rate input').last().fill('365');
   await page.locator('input[type=checkbox]').check();
   assert.equal(await page.locator('.itinerary-hotel-choice:visible').count(),1);
   await page.locator('input[name=hotel]:visible').check();
   await page.locator('button[type=submit]').click();
   assert.equal(await page.evaluate(()=>window.picked.hotel_id),'h2');
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.close();
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
