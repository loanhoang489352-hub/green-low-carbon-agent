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
    for(let i=3;i<=8;i++)day.places[1].candidate_alternatives.push({id:String(i),name:'合成公园'+i});
    mountItineraryCard(document.querySelector('section'),{itinerary:{schema_version:1,task_id:'task',task_version:2,arrival_plan:{status:'verified',origin:'甲站',destination:'杭州',routes:[{type:'公交',steps:['乘甲线']}]},choice_stage:'stop',days:[day]}});
   });
   assert.equal(await page.locator('.itinerary-candidate').count(),8);
   assert.equal(await page.locator('.itinerary-map,.itinerary-tabs,.itinerary-hotel-form').count(),0);
   assert.match(await page.locator('section').innerText(),/直线约/);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.locator('.itinerary-arrival summary').click();
   assert.match(await page.locator('section').innerText(),/乘甲线/);
   await page.getByText(/更多同城候选/).click();
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await page.locator('section').screenshot({path:path.resolve(process.env.STARTUP_EVIDENCE,'choice-'+width+'.png')});
   await page.locator('.itinerary-candidate').nth(7).press('Enter');
   assert.equal(await page.evaluate(()=>window.picked.poi_id),'8');
   await page.close();console.log('PASS',width);
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
