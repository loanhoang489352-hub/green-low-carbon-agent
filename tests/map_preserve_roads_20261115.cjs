const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');const root=path.resolve(__dirname,'..');
const source=fs.readFileSync(process.env.MAP_SOURCE||path.join(root,'web/travel-map.js'),'utf8');
const png=fs.readFileSync(path.join(root,'.dev-run/map-jev-approved-20261115/backend_static.png'));
const data={origin:'合成甲',destination:'合成乙',origin_coord:{lng:116.3974,lat:39.9093},destination_coord:{lng:116.397,lat:39.918},routes:[{type:'步行',polyline:'116.3974,39.9093;116.3974,39.918;116.397,39.918'},{type:'骑行',polyline:'116.3974,39.9093;116.4,39.9093;116.4,39.918;116.397,39.918'}]};
const sdk=`window.maps=[];window.layers=[];class E{constructor(){this.events={};}on(n,f){(this.events[n]||=[]).push(f);}emit(n){for(const f of this.events[n]||[])f();}}
class MockMap extends E{constructor(e,o){super();this.overlays=[];maps.push(this);}getAllOverlays(){return this.overlays;}remove(){this.overlays=[];}setFitView(){}resize(){}destroy(){this.destroyed=true;}}
class Layer extends E{constructor(){super();layers.push(this);}}class O{constructor(o){o.map.overlays.push(this);}on(){}}
window.AMap={Map:MockMap,TileLayer:Layer,Marker:O,Polyline:O,Pixel:class{}};greenAgentAMapLoaded();`;
(async()=>{let browser;try{browser=await chromium.launch({channel:'msedge',headless:true});const page=await browser.newPage();let images=0,external=0;const checks=[];
await page.route('**/*',async route=>{const u=new URL(route.request().url());if(u.hostname==='webapi.amap.com')return route.fulfill({contentType:'text/javascript',body:sdk});if(u.hostname!=='map.test'){external++;return route.abort();}
if(u.pathname==='/')return route.fulfill({contentType:'text/html; charset=utf-8',body:'<!doctype html><meta charset="utf-8"><div id="map" style="width:800px"></div><script src="/travel-map.js"></script>'});
if(u.pathname==='/travel-map.js')return route.fulfill({contentType:'text/javascript; charset=utf-8',body:source});
if(u.pathname==='/api/map/config')return route.fulfill({json:{interactive:true,js_key:'synthetic',service_host:'/_AMapService'}});
if(u.pathname==='/api/staticmap'){images++;return route.fulfill({contentType:'image/png',body:png});}return route.abort();});
await page.clock.install();await page.goto('https://map.test/');await page.evaluate(d=>renderTravelMap(document.getElementById('map'),d,0),data);
await page.waitForFunction(()=>document.getElementById('map')._staticMapStatus==='loaded'&&window.maps?.length===1);
await page.evaluate(()=>{window.savedImage=document.querySelector('.travel-staticmap-bg');layers[0].emit('complete');maps[0].emit('error');});
assert.equal(await page.evaluate(()=>savedImage===document.querySelector('.travel-staticmap-bg')&&savedImage.isConnected),true);assert.equal(images,1);checks.push('SDK error preserves already loaded road image with no duplicate request');
assert.equal(await page.locator('.travel-staticmap-wrap').evaluate(e=>e.style.display),'');assert.equal(await page.locator('.travel-svg-map').evaluate(e=>e.style.paddingTop),'');assert.equal(await page.locator('.travel-preview-control').first().isVisible(),true);checks.push('Fallback restores image, dimensions and native interaction controls');
await page.getByRole('button',{name:'交互地图',exact:true}).click();await page.waitForFunction(()=>maps.length===2);await page.clock.runFor(35010);
assert.equal(await page.evaluate(()=>savedImage===document.querySelector('.travel-staticmap-bg')),true);assert.equal(images,1);checks.push('SDK timeout retains same working road image');
await page.getByRole('button',{name:'交互地图',exact:true}).click();await page.waitForFunction(()=>maps.length===3);
await page.evaluate(d=>{renderTravelMap(document.getElementById('map'),d,1);maps[2].emit('error');},data);
await page.waitForFunction(()=>document.getElementById('map')._staticMapStatus==='loaded');assert.equal(await page.evaluate(()=>savedImage===document.querySelector('.travel-staticmap-bg')),false);assert.equal(images,2);assert.equal(await page.evaluate(()=>document.getElementById('map')._staticMapFocus),1);checks.push('Different selected route redraws instead of preserving stale geometry');
assert.equal(external,0);console.log(JSON.stringify({passed:checks.length,checks,external_requests:0}));
}finally{if(browser)await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
