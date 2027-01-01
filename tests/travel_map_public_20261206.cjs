const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

// Public Beijing landmarks only. This test never uses a user's route or account.
const route = {type:'步行',distance_km:1.3,duration_min:19,cost_yuan:0,carbon_kg:0,
  polyline:'116.397455,39.909187;116.400000,39.909187;116.403874,39.914889'};
const result = {request_kind:'route',origin:'天安门',destination:'故宫博物院',
  origin_coord:{lng:116.397455,lat:39.909187},destination_coord:{lng:116.403874,lat:39.914889},
  routes:[route],recommended:route};
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  const errors=[],failed=[];page.on('pageerror',e=>errors.push(e.message));
  page.on('requestfailed',request=>{if(/amap|staticmap/.test(request.url())) failed.push(new URL(request.url()).pathname+':'+request.failure()?.errorText);});
  try {
    await page.goto('https://greenagent.top/',{waitUntil:'domcontentloaded',timeout:30000});
    await page.waitForFunction(()=>typeof window.addMessage==='function'&&typeof window.renderTravelMap==='function');
    await page.evaluate(data=>addMessage('assistant','公开地标的合成路线',[],[],[],data),result);
    await page.locator('.travel-card .travel-map-placeholder').waitFor();
    await page.waitForFunction(()=>{
      const map=document.querySelector('.travel-card .travel-map-placeholder');
      return map && (map.querySelector('.travel-interactive-map')?.style.visibility==='visible'
        || Boolean(map._mapFallbackMessage));
    },null,{timeout:45000});
    const state=await page.locator('.travel-card .travel-map-placeholder').evaluate(map=>({
      interactive:map.querySelector('.travel-interactive-map')?.style.visibility==='visible',
      static:map._staticMapStatus,status:map.querySelector('.travel-map-status')?.textContent,
      routePaths:map.querySelectorAll('.svg-routes path').length,fallback:map._mapFallbackMessage,
    }));
    const output=path.resolve('.dev-run/travel-map-public-20261206');fs.mkdirSync(output,{recursive:true});
    await page.locator('.travel-card').screenshot({path:path.join(output,'public-map.png')});
    assert.equal(errors.length,0,JSON.stringify(errors));
    assert.equal(state.interactive,true,'Public AMap SDK must display an interactive basemap: '+JSON.stringify({state,failed}));
    assert.ok(state.routePaths>0,'verified geometry remains available beneath interactive map');
    console.log(JSON.stringify({interactive:state.interactive,static:state.static,routePaths:state.routePaths}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
