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
   for (const scope of ['distinct_sites','address_check','legacy']) {
    await page.evaluate(scope=>{
      const host=document.createElement('section');document.body.replaceChildren(host);
      const point={id:'a',name:'同名馆',place_index:1,address:'东路'};
      const other={...point,id:'b',address:scope==='legacy'?'东路':'西路'};
      const entry={...point,candidate_scope:scope==='legacy'?undefined:scope,candidate_alternatives:scope==='distinct_sites'?[]:[point,other]};
      const day={day:1,city:'合成城',requested_places:['同名馆'],places:[entry]};
      mountItineraryCard(host,{itinerary:{schema_version:1,task_id:'task',task_version:2,choice_stage:'stop',days:[day]}});
    },scope);
    assert.equal(await page.locator('.itinerary-candidate').count(),scope==='distinct_sites'?0:scope==='legacy'?1:2);
    assert(await page.locator('.itinerary-edit-stop').isVisible());
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   }
   await page.close();console.log('PASS',width);
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
