const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
// All coordinates, keys, tiles and API calls below are synthetic. This suite
// never opens the production site or requests the device's location.
const source = fs.readFileSync(path.resolve(__dirname, '../web/travel-map.js'), 'utf8');
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=', 'base64');
const data = {
  origin:'合成起点', destination:'合成终点', origin_coord:{lng:116.4,lat:39.9}, destination_coord:{lng:116.42,lat:39.92},
  routes:[{type:'步行',polyline:'116.4,39.9;116.41,39.90;116.42,39.92'},
          {type:'骑行',polyline:'116.4,39.9;116.415,39.915;116.42,39.92'}],
};
const fakeSDK = `
  window.mockMaps=[];
  class MockMap {
    constructor(element,options) {this.element=element;this.options=options;this.overlays=[];this.events={};this.fits=[];this.zoom=options.zoom;window.mockMaps.push(this);
      setTimeout(()=>this.emit(window.mockMapError?'error':'complete'),window.mockCompleteDelay||10);
    }
    on(name,fn){(this.events[name]||(this.events[name]=[])).push(fn);}
    emit(name){for(const fn of this.events[name]||[])fn();}
    remove(items){this.overlays=this.overlays.filter(x=>!items.includes(x));}
    getAllOverlays(){return this.overlays;}
    clearMap(){this.overlays=[];}
    setFitView(overlays){this.fits.push(overlays||this.overlays);}
    resize(){this.resized=true;}
    getZoom(){return this.zoom;}
    getZooms(){return [2,20];}
    setZoom(value){this.zoom=value;}
    destroy(){this.destroyed=true;}
  }
  class MockOverlay {constructor(options){this.options=options;this.events={};options.map.overlays.push(this);} on(name,fn){this.events[name]=fn;}}
  window.AMap={Map:MockMap,Marker:MockOverlay,Polyline:MockOverlay,Pixel:class{constructor(x,y){this.x=x;this.y=y;}}};
  window.greenAgentAMapLoaded();
`;

async function fixture(browser, {disabled=false, delayed=false, mapError=false, failFirstConfig=false, completeDelay=10}={}) {
  const context=await browser.newContext({viewport:{width:1100,height:800}});
  const page=await context.newPage(), errors=[], requests=[];
  let configCalls=0;
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(({mapError,completeDelay})=>{window.mockMapError=mapError;window.mockCompleteDelay=completeDelay;},{mapError,completeDelay});
  await page.route('**/*',async route=>{
    const u=new URL(route.request().url());requests.push(u.origin+u.pathname);
    if(u.origin==='https://webapi.amap.com' && u.pathname==='/maps') {
      if(delayed) await new Promise(resolve=>setTimeout(resolve,120));
      return route.fulfill({contentType:'text/javascript',body:fakeSDK});
    }
    if(u.origin!=='https://green-agent.test') return route.abort();
    if(u.pathname==='/') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><div id="map" data-message-id="synthetic-message" style="width:800px"></div><script src="/travel-map.js"></script>'});
    if(u.pathname==='/travel-map.js') return route.fulfill({contentType:'text/javascript',body:source});
    if(u.pathname==='/api/staticmap') return route.fulfill({contentType:'image/png',body:image});
    if(u.pathname==='/api/map/config') {
      configCalls++;
      if(failFirstConfig&&configCalls===1) return route.fulfill({status:503,contentType:'application/json',body:'{}'});
      return route.fulfill({contentType:'application/json',body:JSON.stringify({interactive:!disabled,js_key:disabled?'':'public-synthetic-js-key',service_host:'/_AMapService',code:disabled?'MAP_JS_DISABLED':'OK'})});
    }
    return route.abort();
  });
  await page.goto('https://green-agent.test/');
  const render=index=>page.evaluate(({data,index})=>window.renderTravelMap(document.getElementById('map'),data,index),{data,index});
  return {context,page,errors,requests,render,configCalls:()=>configCalls};
}

(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const results=[];
  try {
    let f=await fixture(browser,{delayed:true});
    assert.equal(await f.render(0),true);
    await assert.doesNotReject(()=>f.page.locator('.travel-staticmap-bg').waitFor());
    assert.equal(await f.render(1),true);
    await f.page.waitForFunction(()=>window.mockMaps?.length===1 && document.querySelector('.travel-interactive-map').style.visibility==='visible');
    let actual=await f.page.evaluate(()=>{const m=mockMaps[0];return {count:mockMaps.length,focus:document.getElementById('map')._amapFocusIndex,paths:m.overlays.filter(o=>o.options.path).map(o=>({path:o.options.path,weight:o.options.strokeWeight})),fit:m.fits.at(-1).filter(o=>o.options.path).map(o=>o.options.path),drag:m.options.dragEnable,zoom:m.options.zoomEnable};});
    assert.equal(actual.focus,1);assert.equal(actual.count,1);assert.equal(actual.drag,true);assert.equal(actual.zoom,true);
    assert.equal(actual.paths.length,1,'only selected alternative is drawn');
    assert.equal(actual.paths[0].weight,8);assert.deepEqual(actual.fit,[actual.paths[0].path]);
    await f.page.getByRole('button',{name:'放大地图',exact:true}).click();
    assert.equal(await f.page.evaluate(()=>mockMaps[0].getZoom()),14);
    await f.page.evaluate(()=>mockMaps[0].emit('complete'));
    assert.equal(await f.page.evaluate(()=>mockMaps[0].getZoom()),14,'later tile completion must not reset zoom');
    await f.render(0);
    actual=await f.page.evaluate(()=>({count:mockMaps.length,focus:document.getElementById('map')._amapFocusIndex,paths:mockMaps[0].overlays.filter(o=>o.options.path).map(o=>o.options.strokeWeight)}));
    assert.deepEqual(actual,{count:1,focus:0,paths:[8]});
    await f.page.getByRole('button',{name:'静态地图',exact:true}).click();
    assert.equal(await f.page.evaluate(()=>mockMaps[0].destroyed),true);
    assert.equal(await f.page.locator('.travel-staticmap-bg').count(),1);
    assert.equal(await f.page.locator('.travel-interactive-map').count(),0);
    await f.render(1);
    assert.equal(await f.page.evaluate(()=>mockMaps.length),1,'static mode must remain chosen when switching schemes');
    assert.equal(await f.page.locator('.svg-routes path').last().getAttribute('data-route-index'),'1');
    assert.equal(await f.page.locator('.svg-routes path').last().getAttribute('stroke'),'#11998e');
    assert.deepEqual(f.errors,[]);results.push('real static image first; latest pending selection; selected route fit; same map reused; explicit static fallback');await f.context.close();

    f=await fixture(browser,{disabled:true});await f.render(0);
    await f.page.waitForFunction(()=>document.getElementById('map')._staticMapStatus==='loaded' && document.querySelector('.travel-map-status').textContent.includes('高德静态地图'));
    assert.equal(f.requests.filter(u=>u.startsWith('https://webapi.amap.com/')).length,0);
    assert.equal(await f.page.locator('.travel-staticmap-bg').count(),1);assert.deepEqual(f.errors,[]);
    results.push('disabled/unverified dynamic service keeps static basemap without downloading SDK');await f.context.close();

    f=await fixture(browser,{failFirstConfig:true});await f.render(0);
    await f.page.waitForFunction(()=>document.getElementById('map')._staticMapStatus==='loaded' && document.querySelector('.travel-map-status').textContent.includes('高德静态地图'));
    await f.page.getByRole('button',{name:'交互地图',exact:true}).click();
    await f.page.waitForFunction(()=>window.mockMaps?.length===1);
    assert.equal(f.configCalls(),2);assert.deepEqual(f.errors,[]);
    results.push('transient config failure can be retried');await f.context.close();

    f=await fixture(browser,{mapError:true});await f.render(0);
    await f.page.waitForFunction(()=>document.querySelector('.travel-map-status').textContent.includes('服务返回异常'));
    assert.equal(await f.page.evaluate(()=>mockMaps[0].destroyed),true);assert.equal(await f.page.locator('.travel-staticmap-bg').count(),1);assert.deepEqual(f.errors,[]);
    results.push('SDK map errors preserve route and real static image');await f.context.close();

    f=await fixture(browser,{completeDelay:40000});await f.page.clock.install();await f.render(0);
    await f.page.waitForFunction(()=>window.mockMaps?.length===1);
    await f.page.clock.fastForward(36000);
    assert.equal(await f.page.evaluate(()=>mockMaps[0].destroyed),true);
    assert.equal(await f.page.locator('.travel-interactive-map').count(),0);
    assert.equal(await f.page.locator('.travel-staticmap-bg').count(),1);
    assert.equal((await f.page.locator('.travel-map-status').textContent()).includes('加载超时'),true);
    assert.deepEqual(f.errors,[]);results.push('map initialization timeout releases observer/map and preserves static route');await f.context.close();
    console.log(JSON.stringify({passed:results.length,results}));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
