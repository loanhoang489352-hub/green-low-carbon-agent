const fs=require('fs'),path=require('path'),assert=require('node:assert/strict'),vm=require('node:vm');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),source=fs.readFileSync(path.join(root,'web/travel-map.js'),'utf8');
const out=path.join(root,'.dev-run/map-carbon-20261115');
const data={origin:'合成起点',destination:'合成终点',origin_coord:{lng:116.4,lat:39.9},destination_coord:{lng:116.42,lat:39.92},routes:[{type:'步行',polyline:'116.4,39.9;116.42,39.92'},{type:'骑行',polyline:'116.4,39.9;116.41,39.92;116.42,39.92'}]};
const sdk=`window.maps=[];window.layers=[];
class E {constructor(){this.events={};} on(n,f){(this.events[n]||=[]).push(f);} emit(n){for(const f of this.events[n]||[])f();}}
class Layer extends E {constructor(options){super();this.options=options;layers.push(this);}}
class MockMap extends E {constructor(e,o){super();this.options=o;this.overlays=[];this.zoom=o.zoom;maps.push(this);setTimeout(()=>this.emit('complete'),10);} getAllOverlays(){return this.overlays;} remove(){this.overlays=[];} clearMap(){this.overlays=[];} setFitView(){} resize(){} destroy(){this.destroyed=true;} getZoom(){return this.zoom;}getZooms(){return [2,20];}setZoom(z){this.zoom=z;}}
class O {constructor(o){this.options=o;o.map.overlays.push(this);} on(){}}
window.AMap={Map:MockMap,TileLayer:Layer,Marker:O,Polyline:O,Pixel:class {}};greenAgentAMapLoaded();`;
(async()=>{let browser;const checks=[];try{
browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage({viewport:{width:1100,height:800}});const errors=[];let sdkLoads=0,externalRequests=0;
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',async r=>{const u=new URL(r.request().url());
 if(u.hostname==='webapi.amap.com'){sdkLoads++;return r.fulfill({contentType:'text/javascript',body:sdk});}
 if(u.hostname!=='map.test'){externalRequests++;return r.abort();}
 if(u.pathname==='/')return r.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><div id="map" style="width:800px;height:500px"></div><script src="/travel-map.js"></script>'});
 if(u.pathname==='/travel-map.js')return r.fulfill({contentType:'text/javascript',body:source});
 if(u.pathname==='/api/map/config')return r.fulfill({json:{interactive:true,js_key:'synthetic',service_host:'/_AMapService'}});
 return r.abort();
});
await page.clock.install();await page.goto('https://map.test/');
await page.evaluate(d=>renderTravelMap(document.getElementById('map'),d,0),data);
await page.waitForFunction(()=>window.maps?.length===1);await page.clock.runFor(20);
assert.equal(await page.locator('.travel-interactive-map').evaluate(e=>e.style.visibility),'hidden');checks.push('Map.complete cannot certify basemap');
await page.evaluate(()=>layers[0].emit('complete'));
assert.equal(await page.locator('.travel-interactive-map').evaluate(e=>e.style.visibility),'visible');checks.push('TileLayer.complete reveals interactive map');
await page.evaluate(d=>renderTravelMap(document.getElementById('map'),d,1),data);
fs.writeFileSync(path.join(out,'map-fixture-dom.html'),await page.locator('#map').innerHTML());
await page.getByRole('button',{name:'重新加载底图',exact:true}).click();await page.waitForFunction(()=>maps.length===2);
assert.equal(await page.evaluate(()=>maps[0].destroyed),true);assert.equal(await page.evaluate(()=>document.getElementById('map')._amapFocusIndex),1);checks.push('Explicit retry rebuilds map and preserves selection');
await page.evaluate(()=>layers[0].emit('complete'));
assert.equal(await page.locator('.travel-interactive-map').evaluate(e=>e.style.visibility),'hidden');checks.push('Stale tile completion cannot reveal replacement map');
await page.evaluate(()=>document.getElementById('map')._mapRasterAttempted=true);
await page.clock.runFor(35010);
assert.equal(await page.locator('.travel-interactive-map').count(),0);assert.match(await page.locator('.travel-map-status').textContent(),/道路底图加载超时/);assert.equal(await page.locator('svg path[data-route-index]').count()>0,true);checks.push('Basemap timeout retains route and explicit failure');
await page.getByRole('button',{name:'重新加载底图',exact:true}).click();await page.waitForFunction(()=>maps.length===3);await page.evaluate(()=>layers[2].emit('complete'));
assert.equal(await page.locator('.travel-interactive-map').evaluate(e=>e.style.visibility),'visible');assert.equal(sdkLoads,1);checks.push('Retry after timeout reuses SDK only');
await page.evaluate(()=>maps[2].emit('error'));assert.equal(await page.locator('.travel-interactive-map').count(),0);checks.push('Map error falls back without losing controls');
assert.deepEqual(errors,[]);assert.equal(externalRequests,0);
const html=fs.readFileSync(path.join(root,'web/index.html'),'utf8');const code=html.slice(html.indexOf('function travelCarbonLabel('),html.indexOf('function travelCarbonDetails('));const label=vm.runInNewContext('('+code.trim()+')');
assert.match(label({carbon_kg:1,carbon_status:'estimated_scenario',carbon_factor_unit:'kgCO2e/person-km'}),/CO₂e/);
assert.match(label({carbon_kg:1,carbon_factor_unit:'kgCO2/person-km'}),/CO₂\/人/);
assert.equal(label({carbon_kg:null}),'信息不足');checks.push('CO2e, CO2 and missing values display distinctly');
console.log(JSON.stringify({passed:checks.length,checks,external_requests:0,sdk_fixture_loads:sdkLoads}));
fs.writeFileSync(path.join(out,'map-ui-result.json'),JSON.stringify({passed:checks.length,checks,external_requests:0,sdk_fixture_loads:sdkLoads},null,2));
}finally{if(browser)await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});

