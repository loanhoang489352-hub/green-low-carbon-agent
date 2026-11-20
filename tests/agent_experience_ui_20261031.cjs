const assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'), out=path.join(root,'.dev-run/agent-experience-20261031/ui');
const point=(id,lng)=>({id,name:id,lng,lat:30.25,status:'verified',coordinate_system:'gcj02'});
const route=(type,lng)=>({type,distance_km:2,duration_min:20,cost_yuan:null,carbon_kg:null,
  polyline:`${lng},30.25;${lng+.001},30.251;${lng+.01},30.26;${lng+.011},30.261`,
  geometry_segments:[`${lng},30.25;${lng+.001},30.251`,`${lng+.01},30.26;${lng+.011},30.261`],
  steps:Array.from({length:25},(_,i)=>`第${i+1}步：沿提供商步道前行`)});
const a=route('公交甲',120.15), b=route('公交乙',120.16), c=route('骑行',120.17), d=route('步行',120.18);
const fixture={request_kind:'itinerary',itinerary:{schema_version:1,days:[
  {day:1,city:'杭州',places:[point('甲点',120.15),point('乙点',120.17),point('丙点',120.18)],legs:[
    {origin:'甲点',destination:'乙点',routes:[a,b,c,d],recommended:b},
    {origin:'乙点',destination:'丙点',routes:[c,d],recommended:c}]},
  {day:2,city:'苏州',places:[point('丁点',120.16)],legs:[]}
],missing_fields:['hotel']}};
(async()=>{
 fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}), errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>{
   const u=new URL(route.request().url());
   if(u.origin!=='https://green.test')return route.abort();
   if(!u.pathname.startsWith('/api/')){let p=path.join(root,'web',u.pathname==='/'?'index.html':path.basename(u.pathname));return fs.existsSync(p)?route.fulfill({path:p}):route.fulfill({status:404,body:''});}
   if(u.pathname==='/api/staticmap')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><path d="M0 250H800M400 0V500" stroke="#ddd"/><text x="20" y="30">合成底图：验证图层对齐</text></svg>'});
   return route.fulfill({contentType:'application/json',body:JSON.stringify(u.pathname==='/api/map/config'?{interactive:false}:{})});
  });
  await page.goto('https://green.test/');
  await page.evaluate(f=>addMessage('assistant','公共合成行程：切换方案查看比较',[],[],[],f),fixture);
  const card=page.locator('.itinerary-card'), legs=card.locator('.itinerary-leg');
  assert.equal(await legs.nth(0).locator('.itinerary-route-switch button').count(),4);
  assert.equal(await legs.locator('.itinerary-option:visible').count(),2,'one panel per leg');
  assert.equal(await card.locator('.itinerary-steps:visible').count(),0,'walkthroughs collapsed');
  assert.equal(await card.locator('.svg-routes path:not([data-stroke])').count(),4,'two selected legs, two disconnected segments each');
  assert.equal(await legs.nth(0).locator('[aria-pressed=true]').innerText(),'公交乙 · 20分钟 · 推荐');
  await legs.nth(0).getByRole('button',{name:'步行 · 20分钟',exact:true}).click();
  assert.match(await legs.nth(0).locator('.itinerary-option:visible').innerText(),/^步行/);
  assert.equal(await card.locator('.svg-routes path:not([data-stroke])').count(),4,'changing one leg retains the other');
  const ds=await card.locator('.svg-routes path:not([data-stroke])').evaluateAll(xs=>xs.map(x=>x.getAttribute('d')));
  assert(ds.every(x=>(x.match(/M/g)||[]).length===1&&(x.match(/L/g)||[]).length===1),'no bridge across provider gaps');
  const beforeZoom=Number(await card.locator('.travel-staticmap-wrap').getAttribute('data-raster-zoom'));
  await card.getByRole('button',{name:'放大地图预览',exact:true}).click();
  assert.equal(Number(await card.locator('.travel-staticmap-wrap').getAttribute('data-raster-zoom')),beforeZoom+1);
  assert.equal(await card.locator('.travel-map-scene .travel-staticmap-bg').count(),1);
  assert.equal(await card.locator('.travel-map-scene .travel-overlay-svg').count(),1,'basemap and roads share transform');
  const wrap=card.locator('.travel-staticmap-wrap'), box=await wrap.boundingBox();
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2);await page.mouse.down();await page.mouse.move(box.x+box.width/2+30,box.y+box.height/2+20);await page.mouse.up();
  assert.equal(await card.locator('.travel-staticmap-wrap').getAttribute('data-preview-scale'),'1');
  assert(Number(new URL(await card.locator('.travel-staticmap-bg').getAttribute('src'),'https://green.test').searchParams.get('zoom'))===beforeZoom+1);
  await card.getByRole('button',{name:'复位地图预览',exact:true}).click();
  assert.equal(Number(await wrap.getAttribute('data-raster-zoom')),beforeZoom);
  await card.getByRole('tab',{name:'第2天 · 苏州'}).click();
  assert.equal(await card.locator('.svg-routes path').count(),0);
  await card.getByRole('tab',{name:'第1天 · 杭州'}).click();
  assert.match(await legs.nth(0).locator('.itinerary-option:visible').innerText(),/^步行/,'day switch retains user selections');
  for(let i=0;i<12;i++)await legs.nth(0).locator('.itinerary-route-switch button').nth(i%4).click();
  assert.equal(await card.locator('.svg-routes path:not([data-stroke])').count(),4,'fast switching cannot revive stale route');
  await legs.nth(0).locator('.itinerary-directions:visible summary').click();
  assert.equal(await legs.nth(0).locator('.itinerary-steps:visible li').count(),25);
  await legs.nth(0).locator('.itinerary-directions:visible summary').click();
  for(const [w,h]of [[320,700],[390,844],[1280,960]]){
   await page.setViewportSize({width:w,height:h});
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'no page overflow');
   await card.locator('.itinerary-map').scrollIntoViewIfNeeded();
   await page.screenshot({path:path.join(out,`map-${w}.png`)});
   await legs.nth(0).locator('.itinerary-route-switch').scrollIntoViewIfNeeded();
   await page.screenshot({path:path.join(out,`options-${w}.png`)});
  }
  // Rendered direct routes also show only the selected alternative.
  await page.evaluate(routes=>addMessage('assistant','公共合成点对点路线',[],[],[],{origin:'甲',destination:'乙',routes,recommended:routes[0]}),[a,b]);
  const direct=page.locator('.travel-card');
  assert.equal(await direct.locator('.svg-routes path:not([data-stroke])').count(),2);
  await direct.locator('.travel-route').nth(1).click();
  assert.equal(await direct.locator('.svg-routes path:not([data-stroke])').count(),2);
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'result.json'),JSON.stringify({status:'passed',browser:'Microsoft Edge headless',viewports:[320,390,1280],api:'synthetic; external blocked',checks:['compact alternatives','selected per-leg route set','disconnected geometry','static pan and zoom layers','day state','rapid switching','direct route selection','no overflow','no JS errors']},null,2));
  console.log('PASS: compact route panels, segment gaps, zoom/pan, day state, rapid selection, responsive layout');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
