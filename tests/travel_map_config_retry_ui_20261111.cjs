// Offline browser contract: every HTTP request is fulfilled or aborted locally.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const sourcePath = path.resolve(process.argv[2] || path.join(__dirname, '../web/travel-map.js'));
const source = fs.readFileSync(sourcePath, 'utf8');
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=', 'base64');
const data = {origin:'合成甲',destination:'合成乙',origin_coord:{lng:116.4,lat:39.9},destination_coord:{lng:116.42,lat:39.92},
  routes:[{type:'步行',polyline:'116.4,39.9;116.41,39.90;116.42,39.92'},
    {type:'骑行',polyline:'116.4,39.9;116.415,39.915;116.42,39.92'}]};
const fakeSDK = `window.mockMaps=[];
class MockMap {constructor(el,options){this.el=el;this.options=options;this.events={};this.overlays=[];mockMaps.push(this);setTimeout(()=>this.events.complete?.(),10);}
on(n,f){this.events[n]=f;}remove(){}getAllOverlays(){return this.overlays;}clearMap(){this.overlays=[];}
setFitView(){}resize(){}getZoom(){return 13;}getZooms(){return [2,20];}setZoom(){}destroy(){this.destroyed=true;}}
class Overlay {constructor(o){this.options=o;o.map.overlays.push(this);}on(){}}
window.AMap={Map:MockMap,Polyline:Overlay,Marker:Overlay,Pixel:class{}};window.greenAgentAMapLoaded();`;

async function fixture(browser, options={}) {
  const context=await browser.newContext({viewport:{width:1100,height:800},serviceWorkers:'block'});
  const page=await context.newPage(); page.setDefaultTimeout(2500);
  const errors=[], blocked=[];
  let mode=options.mode||'disabled', configCalls=0, sdkCalls=0, hold=null;
  page.on('pageerror',e=>errors.push(e.message));
  await context.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.origin==='https://webapi.amap.com' && u.pathname==='/maps') {
      sdkCalls++;return route.fulfill({contentType:'text/javascript',body:fakeSDK});
    }
    if(u.origin!=='https://green-agent.test') {blocked.push(u.origin+u.pathname);return route.abort();}
    if(u.pathname==='/') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><div id="map" style="width:800px"></div><div id="second" style="width:800px"></div><script src="/travel-map.js"></script>'});
    if(u.pathname==='/travel-map.js') return route.fulfill({contentType:'text/javascript',body:source});
    if(u.pathname==='/api/staticmap') return options.imageFail ? route.abort() : route.fulfill({contentType:'image/png',body:image});
    if(u.pathname==='/api/map/config') {
      configCalls++;const current=mode;
      if(hold) await hold;
      if(current==='failure') return route.fulfill({status:503,contentType:'application/json',body:'{}'});
      const body={interactive:current==='enabled',js_key:current==='unconfigured'?'':'synthetic-public-key',service_host:'/_AMapService',code:current==='enabled'?'OK':current==='unconfigured'?'MAP_JS_NOT_CONFIGURED':'MAP_JS_DISABLED'};
      return route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
    }
    blocked.push(u.pathname);return route.abort();
  });
  await page.goto('https://green-agent.test/');
  const render=(index=0,id='map')=>page.evaluate(({data,index,id})=>window.renderTravelMap(document.getElementById(id),data,index),{data,index,id});
  const settled=()=>page.waitForFunction(()=>document.querySelector('#map .travel-map-status')?.textContent.includes('交互地图'));
  const retry=(id='map')=>page.locator('#'+id).getByRole('button',{name:'重新检查交互地图',exact:true});
  const ready=(id='map')=>page.waitForFunction(id=>document.querySelector('#'+id+' .travel-interactive-map')?.style.visibility==='visible',id);
  return {context,page,render,settled,retry,ready,errors,blocked,setMode:x=>{mode=x;},counts:()=>({configCalls,sdkCalls}),
    hold:()=>{let release;hold=new Promise(resolve=>{release=resolve;});return ()=>{hold=null;release();};}};
}

(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-background-networking']});
  const results=[];
  async function run(name, fn, options={}) {
    let f;
    try {f=await fixture(browser,options);await fn(f);assert.deepEqual(f.errors,[]);assert.deepEqual(f.blocked,[]);results.push({name,passed:true,...f.counts()});}
    catch(e){results.push({name,passed:false,error:e.message,...(f?f.counts():{})});}
    finally {if(f)await f.context.close();}
  }
  try {
    await run('disabled_to_enabled_without_reload',async f=>{
      await f.render();await f.settled();assert.equal(await f.retry().isVisible(),true);
      assert.match(await f.page.locator('#map .travel-map-status').textContent(),/尚未启用/);
      f.setMode('enabled');await f.retry().click();await f.ready();assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:1});
    });
    await run('persistent_disabled_manual_retry_and_passive_cache',async f=>{
      await f.render();await f.settled();await f.render(1);await f.settled();assert.deepEqual(f.counts(),{configCalls:1,sdkCalls:0});
      await f.retry().click();await f.settled();assert.equal(await f.retry().isVisible(),true);assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:0});
    });
    await run('missing_key_recovers_after_explicit_retry',async f=>{
      await f.render();await f.settled();assert.match(await f.page.locator('#map .travel-map-status').textContent(),/尚未配置/);
      f.setMode('enabled');await f.retry().click();await f.ready();assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:1});
    },{mode:'unconfigured'});
    await run('concurrent_clicks_and_cards_share_pending_loader',async f=>{
      await f.render();await f.render(0,'second');await f.settled();
      await f.page.waitForFunction(()=>document.querySelector('#second .travel-map-status')?.textContent.includes('交互地图'));
      f.setMode('enabled');const release=f.hold();
      await f.page.evaluate(()=>{
        document.querySelector('#map [data-map-mode="interactive"]').click();
        document.querySelector('#map [data-map-mode="interactive"]').click();
        document.querySelector('#second [data-map-mode="interactive"]').click();
      });
      await f.page.waitForTimeout(80);assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:0});release();
      await f.ready();await f.ready('second');assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:1});
      assert.equal(await f.page.evaluate(()=>mockMaps.length),2);
    });
    await run('retry_http_failure_remains_retryable',async f=>{
      await f.render();await f.settled();f.setMode('failure');await f.retry().click();
      await f.page.waitForFunction(()=>document.querySelector('#map .travel-map-status')?.textContent.includes('暂不可用'));
      assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:0});f.setMode('enabled');
      await f.page.locator('#map').getByRole('button',{name:'交互地图',exact:true}).click();await f.ready();assert.deepEqual(f.counts(),{configCalls:3,sdkCalls:1});
    });
    await run('removed_card_not_revived_by_retry',async f=>{
      await f.render();await f.settled();f.setMode('enabled');const release=f.hold();await f.retry().click();
      await f.page.waitForTimeout(50);await f.page.evaluate(()=>{window.removedMap=document.getElementById('map');removedMap.remove();});release();
      await f.page.waitForFunction(()=>window.AMap?.Map);assert.equal(await f.page.evaluate(()=>mockMaps.length),0);
      assert.equal(await f.page.evaluate(()=>removedMap._amapMap),null);
    });
    await run('latest_route_survives_pending_retry',async f=>{
      await f.render();await f.settled();f.setMode('enabled');const release=f.hold();await f.retry().click();await f.render(1);release();
      await f.ready();assert.equal(await f.page.evaluate(()=>document.getElementById('map')._amapFocusIndex),1);
      assert.deepEqual(await f.page.evaluate(()=>mockMaps[0].overlays.filter(o=>o.options.path).map(o=>o.options.path)),[[[116.4,39.9],[116.415,39.915],[116.42,39.92]]]);
      assert.deepEqual(f.counts(),{configCalls:2,sdkCalls:1});
    });
    await run('static_failure_keeps_route_and_disabled_reason',async f=>{
      await f.render();await f.settled();await f.page.waitForFunction(()=>document.getElementById('map')._staticMapStatus==='failed');
      const status=await f.page.locator('#map .travel-map-status').textContent();assert.match(status,/底图暂不可用/);assert.match(status,/尚未启用/);
      assert.equal(await f.retry().isVisible(),true);assert.equal(await f.page.locator('#map .svg-routes path').count(),1);assert.equal(f.counts().sdkCalls,0);
    },{imageFail:true});
  } finally {await browser.close();}
  const output={source:sourcePath,passed:results.filter(x=>x.passed).length,failed:results.filter(x=>!x.passed).length,results};
  if(process.argv[3]) fs.writeFileSync(process.argv[3],JSON.stringify(output,null,2));
  console.log(JSON.stringify(output,null,2));if(output.failed)process.exitCode=1;
})().catch(e=>{console.error(e);process.exitCode=1;});
