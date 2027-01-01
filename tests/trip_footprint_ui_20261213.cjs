const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {build}=require('../skills/low-carbon-travel/assets/report.js');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  for(const width of [360,390,1280,1440]){
   const page=await browser.newPage({viewport:{width,height:780},hasTouch:true});
   const trip={title:'方案 1 · 往返与住宿',description:'规划情景约 49.75 kg CO₂e/人 · 交通 5 段 · 住宿 1 晚',
     steps:['住宿 1 间 × 1 晚 × 53.5 = 53.5 kg CO₂e，2 人均摊约 26.75 kg CO₂e/人。',
     '末站返程至原出发点 · '+ '接驳参考'.repeat(25),'酒店因子出处 · https://assets.publishing.service.gov.uk/media/6846a4f55e92539572806125/ghg-conversion-factors-2025-full-set.xlsx']};
   const itinerary={days:[{day:1,places:[],legs:[]}],trip_footprints:[trip,{...trip,title:'方案 2 · 单程与住宿',description:'仅分项 · 返程待查'}]};
   await page.setContent(build({request_kind:'itinerary',itinerary}).html);
   const control=page.locator('.trip-footprints summary').first();
   await control.focus();
   await page.keyboard.press('Enter');
   const panel=page.locator('.trip-footprints details').first();
   assert((await panel.innerText()).includes('26.75'));
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);
   assert((await control.boundingBox()).height>=40);
   await panel.screenshot({path:'.dev-run/footprint-'+width+'.png'});
   await control.tap();
   assert.equal(await panel.getAttribute('open'),null);
   console.log('PASS',width);
   await page.close();
  }
 } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
